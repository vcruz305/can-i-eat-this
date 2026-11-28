"""Drive the app in a real browser: pick a sample plate, run the check, save screenshots + the answer.
usage: e2e.py <url> <sample-label> <outprefix>"""
import json, sys, time
from playwright.sync_api import sync_playwright

url, sample, out = sys.argv[1], sys.argv[2], sys.argv[3]
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={"width": 1920, "height": 1080})
    errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(url); pg.wait_for_timeout(1000)
    pg.click(f"#samples .chip:text('{sample}')"); pg.wait_for_timeout(800)
    pg.click("#go"); t0 = time.time(); k = 0
    while True:
        pg.wait_for_timeout(5000); k += 1
        st = pg.inner_text("#st")
        if k % 8 == 0:
            pg.screenshot(path=f"{out}-{k}.png")
        if st.startswith(("Done", "No answer", "Stopped")) or time.time() - t0 > 1500:
            break
    pg.wait_for_timeout(800); pg.screenshot(path=f"{out}-final.png")
    print("status", pg.inner_text("#st"), "|", pg.inner_text("#stats"), "| secs", round(time.time() - t0))
    open(f"{out}-content.txt", "w").write(pg.evaluate("window.__lastContent || ''"))
    print("errors", errs)
    b.close()
