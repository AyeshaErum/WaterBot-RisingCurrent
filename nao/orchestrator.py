# -*- coding: utf-8 -*-
"""Rising Currents NAO orchestrator. Runs ON the robot (Python 2.7 + NAOqi built in).

    scp nao/orchestrator.py nao@nao.local:/home/nao/
    ssh nao@nao.local "bash -lc 'python /home/nao/orchestrator.py http://<laptop-ip>:5000'"
  app.py must already be running on the laptop.
    one-time, teach the owner's face:  ... orchestrator.py learn <Name>

Eyes:  blue = listening · spinning white = thinking · green = speaking · red = alert · yellow = error
Does, one thing at a time:
  - alert opened/resolved -> red eyes + warning gesture / happy gesture + sentence
  - head tap              -> conversation: listens, answers from live data, listens again ... until "bye"
                             "follow me" -> walks after the face it sees · "stay" / hand tap -> stops
  - face seen             -> head follows faces; greets the owner by name (wave)
  - right hand tap        -> acknowledges the newest open alert (or stops following)
  - idle for a while      -> a small fun animation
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
LISTEN_PAUSE_S = 1.2    # silence that ends a sentence
LISTEN_MAX_S = 12
SPEECH_FACTOR = 2.0     # mic energy > ambient x this = someone talking (raise if fans trigger it)
MAX_TURNS = 8
GREET_COOLDOWN_S = 120
IDLE_FUN_S = 240        # fun animation after this long with nothing happening (0 = off)
TRACKING = "BodyRotation"  # turn towards a voice/face: "Head" (head only) | "BodyRotation" (turns on the spot)
GESTURES = {  # all from this robot's installed animations (test_nao.py lists them); one is picked at random
    "alert": ["animations/Stand/Gestures/No_3", "animations/Stand/Emotions/Negative/Shocked_1",
              "animations/Stand/Gestures/Desperate_1"],
    "happy": ["animations/Stand/Emotions/Positive/Happy_1", "animations/Stand/Gestures/Enthusiastic_4",
              "animations/Stand/Emotions/Positive/Relieved_1"],
    "nod": ["animations/Stand/Gestures/Yes_1", "animations/Stand/Gestures/Yes_2"],
    "think": ["animations/Stand/Gestures/Thinking_1", "animations/Stand/Gestures/Thinking_3",
              "animations/Stand/Waiting/Think_1"],
    "listen": ["animations/Stand/BodyTalk/Listening/Listening_2"],
    "dunno": ["animations/Stand/Gestures/IDontKnow_1", "animations/Stand/Gestures/IDontKnow_2"],
    "wave": ["animations/Stand/Gestures/Hey_1", "animations/Stand/Gestures/Hey_6"],
    "bye": ["animations/Stand/Gestures/BowShort_1"],
    "follow": ["animations/Stand/Gestures/Follow_1", "animations/Stand/Gestures/ComeOn_1"],
    "fun": ["animations/Stand/Waiting/Stretch_1", "animations/Stand/Waiting/ScratchHead_1",
            "animations/Stand/Waiting/ShowMuscles_1", "animations/Stand/Waiting/LookHand_1",
            "animations/Stand/Waiting/Binoculars_1", "animations/Stand/Waiting/Relaxation_1"],
}
EYES = {"green": 0x00FF00, "red": 0xFF0000, "yellow": 0xFFB000, "blue": 0x0060FF, "white": 0xFFFFFF,
        "dim": 0x303030}
SAY_AS = [("mg/L", " milligrams per litre"), ("m³", " cubic metres"), ("kWh", " kilowatt hours"),
          ("°C", " degrees"), ("%", " percent"), ("–", ","), ("·", ",")]
args = [a for a in sys.argv[1:]]
if args and args[0].startswith("http"):
    BACKEND = args.pop(0)
BACKEND = BACKEND.rstrip("/")

# ---------------- robot services ----------------
session = qi.Session()
session.connect("tcp://127.0.0.1:9559")
S = session.service
leds, speech, tts, memory = S("ALLeds"), S("ALAnimatedSpeech"), S("ALTextToSpeech"), S("ALMemory")
anim, recorder, audio, faces = S("ALAnimationPlayer"), S("ALAudioRecorder"), S("ALAudioDevice"), S("ALFaceDetection")
player, tracker, awareness = S("ALAudioPlayer"), S("ALTracker"), S("ALBasicAwareness")
st = {"eyes": None, "alert": False, "following": False, "last_greet": 0, "last_action": time.time(),
      "owner_seen": 0, "last_face": None, "walking": False}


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
    except Exception as e:  # gesture can't play (e.g. sitting): just talk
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


def thinking(fn):
    """Run fn (a slow laptop call) while NAO looks like it is thinking: spinning white eyes + gesture."""
    done, box = threading.Event(), {}

    def work():
        try:
            box["r"] = fn()
        except Exception as e:
            box["e"] = e
        done.set()
    threading.Thread(target=work).start()
    threading.Thread(target=play, args=("think",)).start()
    st["eyes"] = None
    while not done.is_set():
        leds.rotateEyes(EYES["white"], 0.8, 0.8)
    if "e" in box:
        raise box["e"]
    return box["r"]


# ---------------- listening ----------------
audio.enableEnergyComputation()


def record():
    """Record one sentence from the front mic: starts when someone talks, stops at a pause.
    Returns WAV bytes, or None if nobody spoke."""
    levels = []
    for _ in range(5):
        levels.append(audio.getFrontMicEnergy() or 1)
        time.sleep(0.05)
    ambient = sum(levels) / 5.0
    threshold = ambient * SPEECH_FACTOR
    try:
        recorder.stopMicrophonesRecording()
    except Exception:
        pass
    player.playSine(880, 40, 0, 0.15)  # "beep: I'm listening"
    time.sleep(0.2)
    eyes("blue")
    recorder.startMicrophonesRecording(WAV, "wav", 16000, [0, 0, 1, 0])  # front mic
    t0, spoke, quiet, peak = time.time(), None, None, 0
    while True:
        time.sleep(0.1)
        e, now = audio.getFrontMicEnergy(), time.time()
        peak = max(peak, e)
        if e > threshold:
            spoke, quiet = spoke or now, None
        elif spoke and quiet is None:
            quiet = now
        if (not spoke and now - t0 > LISTEN_WAIT_S) or (quiet and now - quiet > LISTEN_PAUSE_S) \
                or now - t0 > LISTEN_MAX_S:
            break
    recorder.stopMicrophonesRecording()
    print("[mic] ambient %d threshold %d peak %d spoke=%s" % (ambient, threshold, peak, bool(spoke)))
    if not spoke:
        return None
    with open(WAV, "rb") as f:
        return f.read()


# ---------------- following ----------------
def awareness_on(on):
    try:
        awareness.resumeAwareness() if on else awareness.pauseAwareness()
    except Exception as e:
        print("[warn] awareness:", e)


def follow(on):
    try:
        tracker.stopTracker()
        tracker.unregisterAllTargets()
        if on:
            awareness_on(False)  # the tracker drives head + legs now
            tracker.registerTarget("Face", 0.15)
            tracker.setRelativePosition([-0.6, 0.0, 0.0, 0.1, 0.1, 0.3])  # keep ~60 cm away
            tracker.setMode("Head")  # main loop switches to "Move" while the known face is in view
            tracker.track("Face")
            st["walking"] = False
        else:
            S("ALMotion").stopMove()
            awareness_on(True)
        st["following"] = on
    except Exception as e:
        print("[warn] follow failed:", e)
        say("Sorry, I cannot follow right now.", "dunno", "yellow")


# ---------------- conversation ----------------
def conversation():
    st["last_action"] = time.time()
    say(random.choice(["Yes? How can I help you?", "I am listening. Ask me about the water.",
                       "Hello! What would you like to know about the well?"]), "listen")
    misses = 0
    for turn in range(MAX_TURNS):
        handle_events()  # an alert still interrupts a conversation
        wav = record()
        if wav is None:
            say("I did not hear anything. Tap my head when you need me.", "bye")
            return
        try:
            r = thinking(lambda: http("/api/v1/listen?new=%d" % (turn == 0), raw=wav, timeout=45))
        except Exception as e:
            print("[warn] listen failed:", e)
            say("Sorry, I cannot reach the farm system right now.", "dunno", "yellow")
            return
        print("[heard]", r.get("heard"))
        if r.get("error") or not r.get("heard"):
            misses += 1
            if misses >= 2:
                say("Sorry, I could not understand. Tap my head to try again.", "dunno", "yellow")
                return
            say("Sorry, I did not catch that. Please say it again.", "dunno", "yellow")
            continue
        cmd = r.get("command")
        if cmd == "bye":
            say("Goodbye! I will keep watching the well.", "bye")
            return
        if cmd == "follow":
            if time.time() - st["owner_seen"] > 5:
                say("I only follow people I know. Please look at me so I can see your face.", "dunno", "yellow")
                continue
            say("Okay %s, I will follow you. Tap my hand or say stay to stop." % st["last_face"], "follow")
            follow(True)
            return
        if cmd == "stay":
            follow(False)
            say("Okay, I will stay here.", "nod")
            continue
        say(r["answer"])
    say("Tap my head if you have more questions.", "nod")


# ---------------- events ----------------
touched = {"FrontTactilTouched": False, "HandRightBackTouched": False}
face_seen = {"name": None}
subscribers = []


def on_touch(key):
    return lambda value: value and touched.__setitem__(key, True)


def on_face(value):
    """FaceDetected: value[1] = [face, face, ..., reco_info]; face[1][2] = learned name ('' = stranger)."""
    try:
        names = [f[1][2] for f in value[1][:-1] if f[1][2]]
    except Exception:
        return  # empty value = face lost
    if names:
        st["owner_seen"] = time.time()
        if st.get("last_face") != names[0]:
            print("[face] recognised", names[0])
    elif st.get("last_face") != "":
        print("[face] someone I don't know")
    st["last_face"] = names[0] if names else ""
    face_seen["name"] = names[0] if names else (face_seen["name"] or "")


for key in touched:
    sub = memory.subscriber(key)
    sub.signal.connect(on_touch(key))
    subscribers.append(sub)  # keep references or callbacks stop
face_sub = memory.subscriber("FaceDetected")
face_sub.signal.connect(on_face)


def handle_events():
    for ev in http("/api/v1/robot/events?after=%d" % st["last_id"]):
        st["last_id"] = ev["id"]
        if ev["kind"] == "alert_open":
            say(ev["speech"], "alert", "red")
        elif ev["kind"] == "alert_resolved":
            say(ev["speech"], "happy")
        elif ev["kind"] == "analysis" and ev.get("speech"):
            say(ev["speech"], None, "red" if st["alert"] else "green")


def greet():
    name, face_seen["name"] = face_seen["name"], None
    if name is None or time.time() - st["last_greet"] < GREET_COOLDOWN_S or st["following"]:
        return
    st["last_greet"] = time.time()
    if name:
        say("Hello %s! Good to see you. Tap my head if you want to talk about the water." % name, "wave")
    else:
        say("Hello! I am Rising Currents. I watch the farm well. Tap my head to talk to me.", "wave")


def skip_old_events():
    last = 0
    while True:
        ev = http("/api/v1/robot/events?after=%d" % last)
        if not ev:
            return last
        last = ev[-1]["id"]


def learn(name):
    """One-time: teach the owner's face (stand in front of NAO, about 50 cm)."""
    say("Hello %s. Please look at my eyes and stay still." % name, "wave")
    for _ in range(5):
        if faces.learnFace(name):
            say("Thank you %s. I will remember your face." % name, "happy")
            return
        time.sleep(1)
    say("Sorry, I could not see your face clearly. Please try again.", "dunno", "yellow")


# ---------------- start ----------------
S("ALRobotPosture").goToPosture("Stand", 0.5)
faces.setRecognitionEnabled(True)
faces.subscribe("RisingCurrents")
if args and args[0] == "learn":
    learn(" ".join(args[1:]) or "owner")
    sys.exit(0)
try:  # built-in: turns towards voices and faces, then keeps looking at the face
    for stimulus in ("Sound", "People", "Movement", "Touch"):
        awareness.setStimulusDetectionEnabled(stimulus, True)
    awareness.setEngagementMode("SemiEngaged")
    awareness.setTrackingMode(TRACKING)
    awareness.setEnabled(True)
except Exception as e:
    print("[warn] basic awareness:", e)

print("[ok] Rising Currents orchestrator running, backend", BACKEND)
st["last_id"] = None
while True:
    try:
        if st["last_id"] is None:
            st["last_id"] = skip_old_events()
            say("Rising Currents is connected. I am watching the well.", "wave")

        handle_events()

        if touched["FrontTactilTouched"]:
            touched["FrontTactilTouched"] = False
            conversation()

        if touched["HandRightBackTouched"]:
            touched["HandRightBackTouched"] = False
            if st["following"]:
                follow(False)
                say("Okay, I stopped.", "nod")
            else:
                open_alerts = http("/api/v1/alerts?status=open")
                if open_alerts:
                    http("/api/v1/alerts/%d/ack" % open_alerts[0]["id"], {})
                    say("Alert acknowledged.", "nod")
                else:
                    say("There are no open alerts.", "nod")

        if st["following"]:  # walk only while the face it follows is one it knows
            known = time.time() - st["owner_seen"] < 2
            if known != st["walking"]:
                tracker.setMode("Move" if known else "Head")
                if not known:
                    S("ALMotion").stopMove()
                print("[follow]", "walking after %s" % st["last_face"] if known else "paused: no known face")
                st["walking"] = known

        greet()

        s = http("/api/v1/state")
        st["alert"] = bool(s.get("alerts_open"))
        eyes("red" if st["alert"] else "dim")  # idle: red while an alert is open
        if IDLE_FUN_S and not st["alert"] and not st["following"] and time.time() - st["last_action"] > IDLE_FUN_S:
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
