"""Cut a rec_plate.py recording: real time for the setup and results; each step's thinking and writing sped up
with an on-screen caption stating the factor (the real per-step and total clocks stay visible in the page).
usage: edit_plate.py <recording-dir> <out.mp4> [model-line]"""
import base64, json, os, re, subprocess, sys
from playwright.sync_api import sync_playwright

rd, out = sys.argv[1], sys.argv[2]
mk = json.load(open(f"{rd}/marks.json"))
names = {p["id"]: p["name"] for p in json.load(open(os.path.join(os.path.dirname(__file__), "..", "app", "people.json")))}
FD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "fonts")
FONT_CSS = re.sub(r"url\(/fonts/([^)]+)\)", lambda m: "url(data:font/woff2;base64,%s)" % base64.b64encode(open(os.path.join(FD, m.group(1)), "rb").read()).decode(),
                  open(os.path.join(FD, "fonts.css")).read())
THINK_TARGET, WRITE_TARGET = 8.0, 4.0

order = ["plate"] + [k for k in mk["steps"] if k != "plate"]
segs = [(mk.get("photo", 0) + 0.8, mk["click"] + 1.0, 1, "intro")]  # start on the loaded photo
labels = {"intro": "One photo, three people. Ling Sante 3.1 Air VL checks the plate for each of them."}
cur = mk["click"] + 1.0
for i, k in enumerate(order):
    st = mk["steps"][k]
    who = "Step 1 · Reading the plate" if k == "plate" else f"Step {i + 1} · Checking {names.get(k, k)}"
    w = st.get("writing") or st.get("done") or st.get("failed")
    end = st.get("done") or st.get("failed") or mk["done"]
    if w - cur > 1:
        f = max(2, round((w - cur) / THINK_TARGET)); segs.append((cur, w, f, f"t{i}")); labels[f"t{i}"] = f"{who} · thinking, shown {f}× faster"
    if end - w > 1:
        f = max(1, round((end - w) / WRITE_TARGET)); segs.append((w, end, f, f"w{i}" if f > 1 else None)); labels[f"w{i}"] = f"{who} · writing, shown {f}× faster"
    cur = end
segs.append((cur, mk["end"] - 0.3, 1, None))
segs = [s for s in segs if s[1] - s[0] > 0.2]

os.makedirs(f"{rd}/labels", exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={"width": 1920, "height": 120})
    for k, t in labels.items():
        pg.set_content(f"""<html><head><style>{FONT_CSS}</style></head>
        <body style="margin:0;background:transparent;display:flex;justify-content:center;align-items:center;height:120px">
        <div style="font:600 30px 'Instrument Sans';color:#fbf8f1;background:rgba(31,45,39,.93);padding:18px 30px;border-radius:16px;
        box-shadow:0 10px 30px rgba(0,0,0,.18)">{t}</div></body></html>""")
        pg.wait_for_timeout(400)
        pg.screenshot(path=f"{rd}/labels/{k}.png", omit_background=True)
    b.close()

used = sorted({s[3] for s in segs if s[3]}, key=list(labels).index)
inputs = ["-i", f"{rd}/raw.webm"]; idx = {}
for k in used:
    idx[k] = len(inputs) // 2; inputs += ["-i", f"{rd}/labels/{k}.png"]
fc = ["[0:v]fps=30,split=%d%s" % (len(segs), "".join(f"[s{j}]" for j in range(len(segs))))]
for j, (a, z, sp, lab) in enumerate(segs):
    chain = f"[s{j}]trim=start={a:.3f}:end={z:.3f},setpts=(PTS-STARTPTS)/{sp}"
    if lab == "intro":  # hold the first frame so the caption can be read
        chain += ",tpad=start_duration=2.5:start_mode=clone"
    if lab:
        chain += f"[v{j}a];[v{j}a][{idx[lab]}:v]overlay=0:{880 if lab != 'intro' else 860}:format=auto"
    fc.append(chain + f",fps=30[v{j}]")
fc.append("".join(f"[v{j}]" for j in range(len(segs))) + f"concat=n={len(segs)}:v=1:a=0,format=yuv420p[out]")
os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex", ";".join(fc), "-map", "[out]",
                "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-movflags", "+faststart", out], check=True)
for s in segs:
    print(f"{s[0]:7.1f} → {s[1]:7.1f}  x{s[2]:<3} {labels.get(s[3], '') if s[3] else ''}")
print("wrote", out)
