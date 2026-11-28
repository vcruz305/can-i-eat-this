"""Run one real check through the app server (no browser) and print each person's verdict.
usage: try_people.py <app-url> <image> <person-id>[,<person-id>...] [repeat]"""
import base64, json, os, sys, urllib.request

url, img, ids = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3].split(",")
people = {p["id"]: p for p in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "people.json")))}
body = {"people": [{k: v for k, v in people[i].items() if k != "color"} for i in ids],
        "image": "data:image/jpeg;base64," + base64.b64encode(open(img, "rb").read()).decode()}
r = urllib.request.Request(url + "/api/check", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
job = json.load(urllib.request.urlopen(r))["job"]
for raw in urllib.request.urlopen(f"{url}/api/job/{job}?from=0", timeout=3600):
    l = raw.decode().strip()
    if not l.startswith("data: "):
        continue
    m = json.loads(l[6:])
    if m["t"] == "result" and m["step"] != "plate":
        d = m["data"]; print(f"== {m['step']}: {d.get('verdict')} | {d.get('headline')}")
        for f in d.get("flags", []):
            print(f"   [{f.get('level')}] {f.get('food')} {f.get('about')}: {f.get('why')} | try {f.get('swap')}")
        print("   good:", d.get("good"), flush=True)
    elif m["t"] == "usage":
        print("  step", m["step"], m["secs"], "s", flush=True)
    elif m["t"] in ("done", "error"):
        print(m); break
