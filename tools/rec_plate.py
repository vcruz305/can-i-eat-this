"""Record a demo of the app in a 1920x1080 browser: pick a sample plate, run the check, tour the result.
Saves raw.webm and marks.json (per-step thinking/writing/done times on the video clock).
usage: rec_plate.py <app-url> <out-dir> [sample label]"""
import json, os, shutil, sys, time
from playwright.sync_api import sync_playwright

url, out = sys.argv[1], sys.argv[2]
sample = sys.argv[3] if len(sys.argv) > 3 else "Sushi platter"
os.makedirs(out, exist_ok=True)
marks = {"steps": {}}
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    ctx = b.new_context(viewport={"width": 1920, "height": 1080}, record_video_dir=out, record_video_size={"width": 1920, "height": 1080})
    pg = ctx.new_page(); t0 = time.time(); T = lambda: round(time.time() - t0, 2)
    errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(url); pg.wait_for_timeout(3500)
    pg.click(f"#samples .chip:text('{sample}')"); marks["photo"] = T(); pg.wait_for_timeout(3000)
    pg.click("#go"); marks["click"] = T()
    seen = {}
    while True:
        pg.wait_for_timeout(250)
        st = pg.evaluate("(() => { const j = window.__app.job(); if (!j) return null; return {fin: j.finished, err: j.error || null, steps: Object.fromEntries(Object.entries(j.steps).map(([k, s]) => [k, s.state]))}; })()")
        if not st:
            continue
        for k, s in st["steps"].items():
            if seen.get(k) != s:
                seen[k] = s; marks["steps"].setdefault(k, {})[s] = T()
                print(T(), k, s, flush=True)
        if st["fin"]:
            marks["done"] = T(); marks["error"] = st["err"]; break
    marks["stats"] = pg.inner_text("#stats"); marks["status"] = pg.inner_text("#st")
    pg.wait_for_timeout(4000)
    # camera tour: ease down to the bottom and back
    h = pg.evaluate("document.documentElement.scrollHeight - innerHeight"); marks["tour"] = [T(), None]
    if h > 20:
        pg.evaluate("""h => new Promise(r => { const d = 5000, s = performance.now();
          const f = now => { const k = Math.min(1, (now - s) / d), e = (1 - Math.cos(Math.PI * k)) / 2; scrollTo(0, h * e);
            k < 1 ? requestAnimationFrame(f) : setTimeout(() => { const s2 = performance.now();
              const g = now => { const k = Math.min(1, (now - s2) / d), e = (1 - Math.cos(Math.PI * k)) / 2; scrollTo(0, h * (1 - e)); k < 1 ? requestAnimationFrame(g) : r(); };
              requestAnimationFrame(g); }, 2500); };
          requestAnimationFrame(f); })""", h)
    pg.wait_for_timeout(3000); marks["tour"][1] = T(); marks["end"] = T()
    pg.screenshot(path=f"{out}/final.png")
    open(f"{out}/content.json", "w").write(json.dumps(pg.evaluate("(() => { const j = window.__app.job(); return Object.fromEntries(Object.entries(j.steps).map(([k, s]) => [k, {result: s.result, secs: s.secs, usage: s.usage, reasoning_chars: (s.reasoning || '').length}])); })()"), indent=1))
    marks["errors"] = errs
    v = pg.video.path(); ctx.close(); b.close()
    shutil.move(v, f"{out}/raw.webm")
json.dump(marks, open(f"{out}/marks.json", "w"), indent=1)
print("RECORDED", json.dumps(marks))
