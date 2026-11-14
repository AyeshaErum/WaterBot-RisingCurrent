# -*- coding: utf-8 -*-
"""Rising Currents NAO orchestrator. Runs ON the robot (Python 2.7 + NAOqi built in).

    scp nao/orchestrator.py nao@nao.local:/home/nao/
    ssh nao@nao.local "bash -lc 'python /home/nao/orchestrator.py http://<laptop-ip>:5000'"

Does, one thing at a time (never two speeches at once):
  1. alert opened   -> red eyes + head-shake + alert sentence
     alert resolved -> green eyes + nod + "resolved"
  2. head tap       -> "Let me check the well" + speaks the plan (how much RO water to mix)
  3. right hand tap -> acknowledges the newest open alert
  4. idle           -> red while an alert is open, else verdict colour
                       (green SAFE, yellow BLEND, red TREAT, white UNKNOWN)
The robot only reads numbers the dashboard already computed; it calculates nothing.
"""
from __future__ import print_function
import glob
import json
import sys
import time
import urllib2

sys.path += glob.glob("/opt/aldebaran/lib/python2.7/site-packages") + \
            glob.glob("/usr/lib/python2.7/site-packages")
import qi

BACKEND = (sys.argv[1] if len(sys.argv) > 1 else "http://192.168.8.106:5000").rstrip("/")
POLL_S = 1.0
GESTURES = {  # picked from the animations installed on this robot (test_nao.py lists them)
    "warning": "animations/Stand/Gestures/No_3",
    "nod": "animations/Stand/Gestures/Yes_1",
    "thinking": "animations/Stand/Gestures/Thinking_1",
    "explain": "animations/Stand/Gestures/Explain_1",
}
EYES = {"green": 0x00FF00, "yellow": 0xFFB000, "red": 0xFF0000, "white": 0xFFFFFF, "blue": 0x0060FF}
VERDICT_EYES = {"SAFE": "green", "BLEND": "yellow", "TREAT": "red", "UNKNOWN": "white"}
SAY_AS = [("mg/L", " milligrams per litre"), ("m³", " cubic metres"), ("kWh", " kilowatt hours"),
          ("°C", " degrees"), ("%", " percent"), ("–", ","), ("·", ",")]


def http(path, body=None):
    req = urllib2.Request(BACKEND + path, json.dumps(body) if body is not None else None,
                          {"Content-Type": "application/json"})
    return json.loads(urllib2.urlopen(req, timeout=5).read())


session = qi.Session()
session.connect("tcp://127.0.0.1:9559")
leds = session.service("ALLeds")
speech = session.service("ALAnimatedSpeech")
memory = session.service("ALMemory")
state = {"eyes": None}


def eyes(colour):
    if state["eyes"] != colour:
        leds.fadeRGB("FaceLeds", EYES[colour], 0.3)
        state["eyes"] = colour


def say(text, gesture=None):
    text = text if isinstance(text, unicode) else text.decode("utf-8")
    for a, b in SAY_AS:
        text = text.replace(a, b)
    text = text.encode("utf-8")
    print("[say]", text)
    try:
        speech.say("^start(%s) %s ^wait(%s)" % (GESTURES[gesture], text, GESTURES[gesture])
                   if gesture else text)
    except Exception as e:  # gesture can't play (e.g. robot sitting): just talk
        print("[warn] gesture failed:", e)
        session.service("ALTextToSpeech").say(text)


# touch sensors set a flag; the main loop handles it (keeps everything one-at-a-time)
touched = {"FrontTactilTouched": False, "HandRightBackTouched": False}
subscribers = []
for key in touched:
    sub = memory.subscriber(key)
    sub.signal.connect(lambda value, k=key: value and touched.__setitem__(k, True))
    subscribers.append(sub)  # keep a reference or the callback stops


def start_id():
    """Skip events from before we started, so old alerts aren't re-announced."""
    last = 0
    while True:
        ev = http("/api/v1/robot/events?after=%d" % last)
        if not ev:
            return last
        last = ev[-1]["id"]


last_id = None
print("[ok] Rising Currents orchestrator running, backend", BACKEND)
while True:
    try:
        if last_id is None:
            last_id = start_id()
            say("Rising Currents is connected. I am watching the well.")

        # 1. alert events
        for ev in http("/api/v1/robot/events?after=%d" % last_id):
            last_id = ev["id"]
            if ev["kind"] == "alert_open":
                eyes("red")
                say(ev["speech"], "warning")
            elif ev["kind"] == "alert_resolved":
                eyes("green")
                say(ev["speech"], "nod")
            elif ev["kind"] == "analysis" and ev.get("speech"):
                say(ev["speech"], "explain")

        # 2. head tap: farmer asks what to do -> the plan from the snapshot
        if touched["FrontTactilTouched"]:
            touched["FrontTactilTouched"] = False
            eyes("blue")
            say("Let me check the well.", "thinking")
            s = http("/api/v1/state")
            say(s["narrative"]["nao_speech"], "explain")
            state["eyes"] = None  # back to verdict colour below

        # 3. right hand tap: acknowledge newest open alert
        if touched["HandRightBackTouched"]:
            touched["HandRightBackTouched"] = False
            open_alerts = http("/api/v1/alerts?status=open")
            if open_alerts:
                http("/api/v1/alerts/%d/ack" % open_alerts[0]["id"], {})
                say("Alert acknowledged.", "nod")
            else:
                say("There are no open alerts.")

        # 4. idle: red while an alert is open, else the verdict colour
        s = http("/api/v1/state")
        eyes("red" if s.get("alerts_open") else VERDICT_EYES.get(s["verdict"]["status"], "white"))
    except Exception as e:  # backend down / Wi-Fi blip: keep running, retry next loop
        print("[warn]", e)
        eyes("white")
    time.sleep(POLL_S)
