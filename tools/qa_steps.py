"""Browser QA of the step-by-step check against tools/fake_openai.py.
Checks: steps run plate -> each person in order, the live thinking box shows under the right card,
a dropped connection / page reload resumes the same job, results land, no errors, no inner scrollers.
usage: qa_steps.py <app-url> <shots-prefix>"""
import sys
from playwright.sync_api import sync_playwright

url, out = sys.argv[1], sys.argv[2]
ok = True


def check(cond, msg):
    global ok
    print(("PASS " if cond else "FAIL ") + msg); ok = ok and cond


with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", headless=True)
    for name, vp, mob in [("desk", {"width": 1920, "height": 1080}, False), ("phone", {"width": 390, "height": 844}, True)]:
        ctx = b.new_context(viewport=vp, is_mobile=mob, has_touch=mob)
        pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(url); pg.wait_for_timeout(800)
        pg.click("#samples .chip >> nth=1"); pg.wait_for_timeout(600)
        pg.click("#go")
        pg.wait_for_function("document.querySelector('#analysis .thought #th-plate') && document.querySelector('#th-plate').textContent.length > 20", timeout=15000)
        check(pg.locator("#analysis.s-thinking").count() == 1, f"{name}: plate step thinking, with live preview")
        check(pg.locator(".card.thinking").count() == 0 and pg.locator(".card.waiting").count() == 3, f"{name}: all three people waiting while the plate is read")
        pg.screenshot(path=f"{out}-{name}-1-plate.png", full_page=mob)
        pg.wait_for_function("document.querySelector('.card[data-id=ernesto] .thought')", timeout=20000)
        pg.wait_for_timeout(1200)
        check(pg.locator("#foods .food").count() >= 5, f"{name}: foods listed once the plate step is done")
        check(pg.locator(".card[data-id=sam].waiting").count() == 1, f"{name}: Sam waits while Ernesto is checked")
        # no flicker: while a card is being written, it must not re-run an entrance animation
        anim = pg.evaluate("[...document.querySelectorAll('.card')].map(c => getComputedStyle(c).animationName)")
        check(all(a == "none" for a in anim), f"{name}: cards have no entrance animation to replay {anim}")
        txt = pg.inner_text(".card[data-id=ernesto] .thought")
        check("ernesto" in txt.lower(), f"{name}: Ernesto's own thinking shows in his card")
        pg.screenshot(path=f"{out}-{name}-2-person.png", full_page=mob)
        jid = pg.evaluate("window.__app.job().id")
        # simulate leaving: reload mid-check (the fetch dies, like a locked phone), then come back
        pg.reload(); pg.wait_for_timeout(1500)
        check(pg.evaluate("window.__app.job() && window.__app.job().id") == jid, f"{name}: same check resumed after reload")
        pg.wait_for_function("document.querySelector('#st').textContent.startsWith('Done') || document.querySelector('#st').textContent.startsWith('Stopped')", timeout=60000)
        pg.wait_for_timeout(500)
        check(pg.inner_text("#st").startswith("Done"), f"{name}: finished: {pg.inner_text('#st')} | {pg.inner_text('#stats')}")
        check(pg.locator(".card.adjust").count() == 1 and pg.locator(".card.yes").count() == 1 and pg.locator(".card.avoid").count() == 1, f"{name}: verdicts Ernesto adjust, Sam yes, Dana avoid")
        check(pg.locator(".card details.why").count() == 3, f"{name}: each card keeps a 'How it reasoned' panel")
        check(pg.locator("#analysis details.why").count() == 1, f"{name}: plate keeps a 'How it read the photo' panel")
        sc = pg.evaluate("""() => [...document.querySelectorAll('*')].filter(e => { const s = getComputedStyle(e); return /(auto|scroll)/.test(s.overflowY + s.overflowX) && (e.scrollHeight > e.clientHeight + 1); }).map(e => e.tagName + '.' + e.className)""")
        check(not sc, f"{name}: no inner scrollers {sc}")
        check(pg.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{name}: no sideways overflow")
        pg.screenshot(path=f"{out}-{name}-3-done.png", full_page=mob)
        # re-check with a corrected food: no plate model call, people re-judged
        pg.fill("#foods .food .name >> nth=0", "cucumber rolls (kappa maki)")
        pg.click("#recheck")
        pg.wait_for_function("document.querySelector('#st').textContent.startsWith('Done')", timeout=60000)
        check("corrected" in pg.inner_text("#analysis").lower(), f"{name}: re-check skips the photo step")
        check(not errs, f"{name}: no page errors {errs}")
        ctx.close()
    b.close()
print("ALL PASS" if ok else "SOME FAILED")
