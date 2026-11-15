# -*- coding: utf-8 -*-
"""Rising Currents NAO orchestrator. Runs ON the robot (Python 2.7 + NAOqi built in).

    scp nao/orchestrator.py nao@nao.local:/home/nao/
    ssh nao@nao.local "bash -lc 'python /home/nao/orchestrator.py http://<laptop-ip>:5000'"
  app.py must already be running on the laptop.

Eyes:  blue = listening · spinning white = thinking · green = speaking · red = alert · yellow = error
Does, one thing at a time:
  - start                 -> intro speech + applause
  - threshold alert       -> "Alert!" (red) -> the issue -> 2 s -> the fix (LLM, template if slow/offline)
  - alert resolved        -> happy gesture + sentence
  - head tap              -> conversation: listens, answers from live data, listens again ... until "bye"
  - right hand tap        -> acknowledges the newest open alert
  - always                -> stays standing; turns towards voices
The robot only speaks numbers the dashboard computed; it calculates nothing.
"""
from __future__ import print_function
import glob
import json
import os
import random
import sys
import threading
import time
import urllib2

sys.stdout = os.fdopen(sys.stdout.fileno(), "w", 0)  # print immediately over ssh
sys.path += glob.glob("/opt/aldebaran/lib/python2.7/site-packages") + \
            glob.glob("/usr/lib/python2.7/site-packages")
import qi

# ---------------- settings (tune here) ----------------
BACKEND = "http://192.168.8.106:5000"  # laptop running app.py (check with ipconfig); or pass as argument
POLL_S = 1.0
WAV = "/home/nao/rc_turn.wav"
LISTEN_WAIT_S = 6       # end the turn if nobody starts talking within this
LISTEN_PAUSE_S = 1.0    # silence that ends a sentence (shorter = faster replies, but may cut slow talkers)
MIN_SPEECH_S = 1.5      # never stop listening sooner than this after you start talking
LISTEN_MAX_S = 10
SPEECH_FACTOR = 1.4     # mic energy > quietest background x this = someone talking (raise if fans trigger it)
MAX_TURNS = 8
INTRO = ("Hello everyone," " welcome to the Smart WaterBot Challenge. "
         "I am so excited to introduce an unstoppable team. So please give a huge, energetic "
         "round of applause for Team Rising Currents!")
FIX_QUESTION = ("An alert just opened. In at most two short spoken sentences, tell the farmer exactly "
                "how to fix it, with the numbers from the data.")
SETTLE_MIN_S = 1        # after an alert opens, wait at least this long ...
SETTLE_MAX_S = 12       # ... until the reading is steady, but never longer than this
SETTLE_PCT = 0.03       # "steady" = average within 3% of the live reading and of the last check
THRESHOLD_ALERTS = ("tds_high", "ph_low", "ph_high", "turbidity_high", "level_drop")  # get an LLM fix
IDLE_FUN_S = 240        # fun animation after this long with nothing happening (0 = off)
GESTURES = {  # all from this robot's installed animations (test_nao.py lists them); one is picked at random
    "alert": ["animations/Stand/Gestures/No_3", "animations/Stand/Emotions/Negative/Shocked_1",
              "animations/Stand/Gestures/Desperate_1"],
    "happy": ["animations/Stand/Emotions/Positive/Happy_1", "animations/Stand/Gestures/Enthusiastic_4",
              "animations/Stand/Emotions/Positive/Relieved_1"],
    "nod": ["animations/Stand/Gestures/Yes_1", "animations/Stand/Gestures/Yes_2"],
    "dunno": ["animations/Stand/Gestures/IDontKnow_1", "animations/Stand/Gestures/IDontKnow_2"],
    "bye": ["animations/Stand/Gestures/BowShort_1"],
    "excited": ["animations/Stand/Gestures/Enthusiastic_4", "animations/Stand/Emotions/Positive/Excited_1"],
    "applause": ["animations/Stand/Gestures/Applause_1"],
    "fun": ["animations/Stand/Waiting/Stretch_1", "animations/Stand/Waiting/ScratchHead_1",
            "animations/Stand/Waiting/ShowMuscles_1", "animations/Stand/Waiting/LookHand_1",
            "animations/Stand/Waiting/Binoculars_1"],
}
EYES = {"green": 0x00FF00, "red": 0xFF0000, "yellow": 0xFFB000, "blue": 0x0060FF, "white": 0xFFFFFF,
        "dim": 0x303030}
SAY_AS = [("mg/L", " milligrams per litre"), ("m³", " cubic metres"), ("kWh", " kilowatt hours"),
          ("°C", " degrees"), ("%", " percent"), ("–", ","), ("·", ",")]
if len(sys.argv) > 1:
    BACKEND = sys.argv[1]
BACKEND = BACKEND.rstrip("/")

# ---------------- robot services ----------------
# stop older copies of this script (closing PowerShell doesn't always end them; a stuck one blocks speech)
for pid in os.popen("pgrep -f orchestrator.py").read().split():
    if int(pid) not in (os.getpid(), os.getppid()):
        os.system("kill %s" % pid)
        print("[ok] stopped old orchestrator", pid)
session = qi.Session()
session.connect("tcp://127.0.0.1:9559")
S = session.service
leds, speech, tts, memory = S("ALLeds"), S("ALAnimatedSpeech"), S("ALTextToSpeech"), S("ALMemory")
anim, recorder, audio = S("ALAnimationPlayer"), S("ALAudioRecorder"), S("ALAudioDevice")
player, awareness, posture = S("ALAudioPlayer"), S("ALBasicAwareness"), S("ALRobotPosture")
tts.stopAll()  # clear speech left over from a stopped copy
st = {"eyes": None, "alert": False, "last_action": time.time(), "stand_check": 0, "last_id": None}


def eyes(colour):
    if st["eyes"] != colour:
        leds.fadeRGB("FaceLeds", EYES[colour], 0.2)
        st["eyes"] = colour


def gesture(kind):
    return random.choice(GESTURES[kind])


def say(text, kind=None, colour="green"):
    """Speak with green eyes (red for alerts, yellow for errors). kind = gesture; none = natural body talk."""
    text = text if isinstance(text, unicode) else text.decode("utf-8")
    for a, b in SAY_AS:
        text = text.replace(a, b)
    text = text.encode("utf-8")
    print("[say]", text)
    eyes(colour)
    try:
        if kind:
            g = gesture(kind)
            speech.say("^start(%s) %s ^wait(%s)" % (g, text, g))
        else:
            speech.say(text, {"bodyLanguageMode": "contextual"})
    except Exception as e:
        print("[warn] gesture failed:", e)
        tts.say(text)
    st["last_action"] = time.time()


def play(kind):
    try:
        anim.run(gesture(kind))
    except Exception as e:
        print("[warn] animation failed:", e)


def http(path, body=None, raw=None, timeout=5):
    data = raw if raw is not None else (json.dumps(body) if body is not None else None)
    req = urllib2.Request(BACKEND + path, data,
                          {"Content-Type": "audio/wav" if raw is not None else "application/json"})
    return json.loads(urllib2.urlopen(req, timeout=timeout).read())


def background(fn):
    """Start fn in a thread now; returns (done_event, result_box)."""
    done, box = threading.Event(), {}

    def work():
        try:
            box["r"] = fn()
        except Exception as e:
            box["e"] = e
        done.set()
    threading.Thread(target=work).start()
    return done, box


def result(done, box):
    done.wait()
    if "e" in box:
        raise box["e"]
    return box["r"]


def thinking(fn):
    """Run fn (a laptop call) while NAO's eyes spin white."""
    done, box = background(fn)
    st["eyes"] = None
    while not done.is_set():
        leds.rotateEyes(EYES["white"], 0.5, 0.5)
    return result(done, box)


def stand():
    """Never sit: stand back up if anything left NAO not standing."""
    try:
        if posture.getPostureFamily() != "Standing":
            print("[ok] standing back up")
            posture.goToPosture("Stand", 0.5)
    except Exception as e:
        print("[warn] stand:", e)


def awareness_on(on):
    try:
        awareness.resumeAwareness() if on else awareness.pauseAwareness()
    except Exception as e:
        print("[warn] awareness:", e)


# ---------------- listening ----------------
audio.enableEnergyComputation()


def record():
    """Record one sentence from the front mic: waits for the beep to finish, starts when someone has
    talked for a moment, stops after a pause (never before MIN_SPEECH_S). None if nobody spoke."""
    awareness_on(False)  # no head/body motors whirring into the mic while listening
    try:
        recorder.stopMicrophonesRecording()
    except Exception:
        pass
    player.playSine(880, 40, 0, 0.12)  # "beep: I'm listening"
    time.sleep(0.4)                    # let the beep die out so the mic doesn't take it for speech
    levels = []
    for _ in range(6):
        levels.append(audio.getFrontMicEnergy() or 1)
        time.sleep(0.05)
    ambient = min(levels)  # quietest sample: a leftover beep echo can't inflate it
    threshold = ambient * SPEECH_FACTOR
    eyes("blue")
    print("[listen] speak now (blue eyes)")
    recorder.startMicrophonesRecording(WAV, "wav", 16000, [0, 0, 1, 0])  # front mic
    t0, spoke, quiet, loud_run, trace = time.time(), None, None, 0, []
    while True:
        time.sleep(0.05)
        e, now = audio.getFrontMicEnergy(), time.time()
        trace.append(e)
        loud_run = loud_run + 1 if e > threshold else 0
        if loud_run >= 3 and not spoke:           # 0.15 s of sound = someone is talking (not a click)
            spoke = now - 0.15
        if spoke:
            quiet = None if e > threshold else (quiet or now)
        if not spoke and now - t0 > LISTEN_WAIT_S:
            break
        if spoke and quiet and now - quiet > LISTEN_PAUSE_S and now - spoke > MIN_SPEECH_S:
            break
        if now - t0 > LISTEN_MAX_S:
            break
    recorder.stopMicrophonesRecording()
    awareness_on(True)
    print("[mic] %.1f s recorded, ambient %d threshold %d spoke=%s" % (time.time() - t0, ambient, threshold, bool(spoke)))
    print("[mic] levels:", " ".join(str(int(x)) for x in trace[::2][:60]))  # every 0.1 s, for tuning
    # even if the energy check missed the voice, send it: speech-to-text decides if anyone spoke
    with open(WAV, "rb") as f:
        return f.read()


# ---------------- conversation ----------------
def conversation():
    say(random.choice(["Yes?", "I am listening.", "How can I help?"]))
    misses = 0
    for turn in range(MAX_TURNS):
        handle_events()  # an alert still interrupts a conversation
        wav = record()
        t = time.time()
        try:
            r = thinking(lambda: http("/api/v1/listen?new=%d" % (turn == 0), raw=wav, timeout=30))
        except Exception as e:
            print("[warn] listen failed:", e)
            say("Sorry, I cannot reach the farm system right now.", "dunno", "yellow")
            return
        print("[farmer said]", (r.get("heard") or u"(nothing understood)").encode("utf-8"))
        print("[time] laptop %.1f s (speech-to-text %s s, answer %s s by %s)"
              % (time.time() - t, r.get("stt_s"), r.get("answer_s"), r.get("generated_by")))
        if not r.get("heard"):  # (an "error" with an answer = LLM failed, template answered: fine)
            misses += 1
            if misses >= 2:
                say("Sorry, I could not understand. Tap my head to try again.", "dunno", "yellow")
                return
            say("Sorry, I did not catch that. Please say it again.", "dunno", "yellow")
            continue
        if r.get("command") == "bye":
            say("Goodbye! I will keep watching the well.", "bye")
            return
        say(r["answer"])
    say("Tap my head if you have more questions.", "nod")


# ---------------- events ----------------
touched = {"FrontTactilTouched": False, "HandRightBackTouched": False}
subscribers = []


def on_touch(key):
    return lambda value: value and touched.__setitem__(key, True)


for key in touched:
    sub = memory.subscriber(key)
    sub.signal.connect(on_touch(key))
    subscribers.append(sub)  # keep references or callbacks stop


def handle_events():
    for ev in http("/api/v1/robot/events?after=%d" % st["last_id"]):
        st["last_id"] = ev["id"]
        if ev["kind"] == "alert_open":
            alert = settled_alert(ev["alert_id"], ev.get("type"))
            if alert is None:
                print("[alert] closed again before it settled - not announced")
                continue
            real = ev.get("type") in THRESHOLD_ALERTS  # sensor faults: say the issue, no LLM call
            if real:  # ask for the fix now (from settled numbers); ready by the time "Alert!" is said
                fix = background(lambda: http("/api/v1/ask", {"question": FIX_QUESTION, "voice": True}, timeout=20))
            say("Alert! " + (alert.get("speech") or ev["speech"]), "alert", "red")
            if real:
                time.sleep(2)
                try:
                    r = result(*fix)
                    print("[fix by %s]" % r.get("generated_by"))
                    say(r["answer"])
                except Exception as e:
                    print("[warn] remediation failed:", e)
                    say("Please check the dashboard for the fix.", "dunno", "yellow")
            st["eyes"] = None
        elif ev["kind"] == "alert_resolved":
            say(ev["speech"], "happy")


def settled_alert(alert_id, type_):
    """Wait until the salt reading stops moving (the probe was just dipped, the average is still
    catching up), then return the alert with its live sentence. None if it closed meanwhile."""
    t0, last = time.time(), None
    while True:
        s = http("/api/v1/state")
        alert = next((a for a in s.get("alerts_open", []) if a["id"] == alert_id), None)
        raw, avg = s["readings"].get("tds_mgL"), s["smoothed"].get("tds_mgL")
        waited = time.time() - t0
        steady = raw and avg and abs(avg - raw) <= SETTLE_PCT * raw and last and abs(avg - last) <= SETTLE_PCT * avg
        if type_ != "tds_high":
            steady = True  # only the salt reading needs to settle
        if alert is None or (waited >= SETTLE_MIN_S and steady) or waited >= SETTLE_MAX_S:
            print("[alert] settled after %.1f s at %s mg/L" % (waited, avg))
            return alert
        last = avg
        time.sleep(1)


def skip_old_events():
    last = 0
    while True:
        ev = http("/api/v1/robot/events?after=%d" % last)
        if not ev:
            return last
        last = ev[-1]["id"]


# ---------------- start ----------------
posture.goToPosture("Stand", 0.5)
try:  # built-in: turns its head towards voices and people
    awareness.setStimulusDetectionEnabled("Sound", True)
    awareness.setEngagementMode("SemiEngaged")
    awareness.setTrackingMode("Head")
    awareness.setEnabled(True)
except Exception as e:
    print("[warn] basic awareness:", e)

print("[ok] Rising Currents orchestrator running, backend", BACKEND)
while True:
    try:
        if st["last_id"] is None:
            st["last_id"] = skip_old_events()
            say(INTRO, "excited")
            play("applause")

        handle_events()

        if touched["FrontTactilTouched"]:
            touched["FrontTactilTouched"] = False
            conversation()
            touched["FrontTactilTouched"] = False  # ignore taps made while talking

        if touched["HandRightBackTouched"]:
            touched["HandRightBackTouched"] = False
            open_alerts = http("/api/v1/alerts?status=open")
            if open_alerts:
                http("/api/v1/alerts/%d/ack" % open_alerts[0]["id"], {})
                say("Alert.", "nod")
            # else:
            #     say("There are no open alerts.", "nod")

        if time.time() - st["stand_check"] > 5:
            st["stand_check"] = time.time()
            stand()

        s = http("/api/v1/state")
        st["alert"] = bool(s.get("alerts_open"))
        eyes("red" if st["alert"] else "dim")  # idle: red while an alert is open
        if IDLE_FUN_S and not st["alert"] and time.time() - st["last_action"] > IDLE_FUN_S:
            play("fun")
            st["last_action"] = time.time()
        st["offline_said"] = False
    except Exception as e:  # backend down / Wi-Fi blip: yellow eyes, say it once, keep running
        print("[warn]", e)
        if not st.get("offline_said"):
            say("I cannot reach the farm system. Is the dashboard running on the laptop?", "dunno", "yellow")
            st["offline_said"] = True
        eyes("yellow")
    time.sleep(POLL_S)
