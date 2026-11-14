# -*- coding: utf-8 -*-
"""NAO smoke test: connect, report, red eyes + speech + gesture, green eyes.

Python 2.7 and 3 compatible (NAOqi on the robot is Python 2.7).
Easiest: run it ON the robot, nothing to install on the laptop:
    scp nao/test_nao.py nao@<NAO_IP>:/home/nao/
    ssh nao@<NAO_IP> python /home/nao/test_nao.py
Or from a laptop that has the NAOqi Python SDK (pynaoqi):
    python nao/test_nao.py <NAO_IP>
"""
from __future__ import print_function
import socket
import sys
import time

ip = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1"
port = int(sys.argv[2]) if len(sys.argv) > 2 else 9559

# 1. plain network check (no SDK needed)
s = socket.socket()
s.settimeout(3)
try:
    s.connect((ip, port))
    print("[ok] NAOqi port %s:%d reachable" % (ip, port))
except Exception as e:
    sys.exit("[fail] cannot reach %s:%d (%s) - same Wi-Fi? robot awake?" % (ip, port, e))
finally:
    s.close()

# non-interactive ssh skips the robot's profile, so add NAOqi's usual folders ourselves
import glob
sys.path += glob.glob("/opt/aldebaran/lib/python2.7/site-packages") + \
            glob.glob("/usr/lib/python2.7/site-packages")
try:
    import qi  # NAOqi SDK; built into the robot
except ImportError:
    import subprocess
    print("[fail] qi not found. Python modules named qi/naoqi on this machine:")
    print(subprocess.check_output("find / -name 'qi' -o -name 'naoqi.py' 2>/dev/null | grep -i python | head",
                                  shell=True).decode())
    sys.exit(1)

session = qi.Session()
session.connect("tcp://%s:%d" % (ip, port))
print("[ok] NAOqi session connected")

system = session.service("ALSystem")
print("     robot name :", system.robotName())
print("     NAOqi      :", system.systemVersion())
print("     battery    : %s%%" % session.service("ALBattery").getBatteryCharge())

# 2. which animations exist (we pick gestures for nao_config.py from this list)
behaviors = session.service("ALBehaviorManager").getInstalledBehaviors()
anims = sorted(b for b in behaviors if "animation" in b.lower())
print("[ok] %d installed behaviors, %d animations. Animations:" % (len(behaviors), len(anims)))
for a in anims:
    print("     ", a)

# 3. alert look: red eyes + speech + gesture
leds = session.service("ALLeds")
tts = session.service("ALTextToSpeech")
leds.fadeRGB("FaceLeds", 0xFF0000, 0.3)
try:
    session.service("ALRobotPosture").goToPosture("Stand", 0.5)
    session.service("ALAnimatedSpeech").say(
        "^start(animations/Stand/Gestures/No_3) Test alert. Salt level is high. ^wait(animations/Stand/Gestures/No_3)")
except Exception as e:  # animation missing or robot not able to stand: still speak
    print("[warn] gesture failed (%s), plain speech instead" % e)
    tts.say("Test alert. Salt level is high.")

# 4. resolved look: green eyes
time.sleep(1)
leds.fadeRGB("FaceLeds", 0x00FF00, 0.3)
tts.say("Test complete. Rising Currents can talk to me.")
time.sleep(2)
leds.reset("FaceLeds")
print("[ok] done: you should have seen red eyes, heard the alert, then green eyes")
