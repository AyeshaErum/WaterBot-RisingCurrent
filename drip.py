import json, time, urllib.request
B, M = "http://127.0.0.1:5055", "http://127.0.0.1:5056"
get = lambda u: json.loads(urllib.request.urlopen(u, timeout=10).read())
for _ in range(30):
    try: get(B + "/api/v1/state"); break
    except Exception: time.sleep(1)
tds = 300.0
get(M + f"/set?tds={tds}"); time.sleep(40)   # steady
f = get(B + "/api/v1/state")["forecast"]; print("steady:", f and (f["trend"], f["slope_mgL_per_min"], f["minutes_to_limit"], f["window_points"]))
for i in range(60):                           # drip +60 mg/L per min
    tds += 2; get(M + f"/set?tds={tds}"); time.sleep(2)
    if i % 15 == 14:
        f = get(B + "/api/v1/state")["forecast"]
        print(f"tds={tds:.0f}", f and (f["trend"], f["slope_mgL_per_min"], f["r2"], f["minutes_to_limit"]))
r = urllib.request.Request(B + "/api/v1/ask", json.dumps({"question": "Is it getting worse?"}).encode(), {"Content-Type": "application/json"})
print("ask:", json.loads(urllib.request.urlopen(r).read())["answer"])
