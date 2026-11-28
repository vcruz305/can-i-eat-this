#!/usr/bin/env python3
"""Can I Eat This? backend: serves the UI and runs each meal check as a background job.

A check runs in steps, one model call each:
  1. "plate"  - look at the photo, list the foods, portions and nutrients   (skipped when the user sends corrected foods)
  2. one step per person - judge the plate against that person's health profile
The job keeps running on the server if the browser goes away (phone locked, app switched);
the page reconnects and replays the events it missed.

Works with any OpenAI-compatible chat endpoint (needs a vision model for step 1). The endpoint can be set
  - in the page (Settings: base URL, API key, model), sent with each request, or
  - as server defaults via env: LING_BASE_URL / LING_API_KEY / LING_MODEL
    (OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_MODEL also work).
Other env: HW_LABEL (header label), PORT (default 8777), MAX_TOKENS (default 16000 per step),
ALLOW_CLIENT_ENDPOINT=0 to ignore endpoints sent by the page, MAX_PARALLEL (model calls at once, default 1).

POST /api/check {"people": [...], "image": "data:image/...;base64,..." | "foods": [...], "endpoint"?: {...}} -> {"job": id}
GET  /api/job/<id>?from=N  -> text/event-stream, replays events N.. then follows live:
  {"t":"queued","ahead":k}  {"t":"step","step":"plate"|person-id,"state":"start"|"done"|"failed"}
  {"t":"reasoning","step":s,"d":text}  {"t":"content","step":s,"d":delta}
  {"t":"result","step":s,"data":{...}}  {"t":"usage","step":s,"usage":{..},"secs":..}
  {"t":"done","secs":..,"usage":{prompt_tokens,completion_tokens}}  {"t":"error","msg":..}
  every event carries "i" (its index) so the page can resume with ?from=i+1
POST /api/models {"endpoint"?: {...}} -> {"models": [...]} from GET <base>/models
"""
import json, os, threading, time, urllib.error, urllib.parse, urllib.request, uuid
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
env = lambda *names, default="": next((os.environ[n] for n in names if os.environ.get(n)), default)
BASE = env("LING_BASE_URL", "OPENAI_BASE_URL").rstrip("/")
KEY = env("LING_API_KEY", "OPENAI_API_KEY")
MODEL = env("LING_MODEL", "OPENAI_MODEL", default="lingsante-3.1-air-vl")
ALLOW_CLIENT = os.environ.get("ALLOW_CLIENT_ENDPOINT", "1") != "0"
HW = os.environ.get("HW_LABEL", "")
MAXTOK = int(os.environ.get("MAX_TOKENS", "16000"))
GATE = threading.BoundedSemaphore(int(os.environ.get("MAX_PARALLEL", "1")))
JOB_TTL = 3 * 3600

PLATE_SYSTEM = """You are the eyes of "Can I Eat This?", a medical-first meal checker. Look at ONE photo of a meal and describe exactly what is on it, the way a careful clinical dietitian would before judging it.

Identify every food and drink you can see, and anything usually served with it that matters (e.g. soy sauce with sushi). Estimate each portion and the nutrients of that portion (best single estimates). Note what matters medically and is visible: a runny yolk, rare or raw meat or fish, shellfish, sauces, fried coating, cheese type, processed or cured meat, alcohol, how it seems to be cooked.

Reply with ONLY one JSON object, no prose before or after:
{
 "summary": "what this meal is, max 14 words",
 "foods": [ {"id": "f1", "name": "short name", "portion": "e.g. 2 eggs, about 100 g", "confidence": "high"|"medium"|"low", "seen": "what in the photo matters medically, max 12 words",
             "nutrients": {"kcal": 0, "carbs_g": 0, "sugar_g": 0, "fiber_g": 0, "protein_g": 0, "fat_g": 0, "sodium_mg": 0, "potassium_mg": 0}} ],
 "caveats": ["what a photo cannot show that matters, max 14 words each"]
}
At most 10 foods (group tiny garnishes), at most 2 caveats."""

PERSON_SYSTEM = """You are the judgement of "Can I Eat This?", a medical-first meal checker. You get the foods on a plate (already identified from a photo) and ONE person's health profile. Decide whether this plate suits THEIR health, the way a careful clinical dietitian would.

Check the plate against ALL of their conditions, medicines, allergies, intolerances, diet and goals. Think about:
- condition rules: diabetes (carbs, sugar, fibre); kidney disease (potassium, phosphorus, sodium, protein); high blood pressure and heart failure (sodium); gout (purines, alcohol, fructose); celiac (gluten, including hidden sources: sausages, sauces, batter, soy sauce); lactose intolerance; IBS (high-FODMAP foods); high cholesterol (saturated fat); pregnancy (listeria, raw or undercooked meat, fish and eggs, high-mercury fish, alcohol, unpasteurised dairy, liver); cancer treatment or a weak immune system (food safety: raw or undercooked meat, fish, shellfish or eggs, unpasteurised dairy, deli meats, sprouts).
- medicine-food interactions: warfarin (keep vitamin K steady, alcohol, cranberry); statins (grapefruit); MAOIs and linezolid (tyramine: aged cheese, cured meats, soy sauce); ACE inhibitors, ARBs, spironolactone (potassium); levothyroxine (soy, calcium, coffee timing); metformin and sulfonylureas (alcohol, skipped carbs); lithium (sodium swings); tetracyclines and quinolones (dairy, calcium); and any others relevant to the listed medicines.
- allergies: if an allergen is present OR cannot be ruled out (sauces, shared oil, hidden ingredients, related species such as molluscs with a shellfish allergy), flag it. Never call a food allergen-free.

Verdict: "yes" = fine as served; "adjust" = fine with the changes you name; "avoid" = something here is a real risk for this person (an allergen, a food-safety risk while immunocompromised or pregnant, a serious interaction).

Reply with ONLY one JSON object, no prose before or after:
{"verdict": "yes"|"adjust"|"avoid", "headline": "max 16 words, plain language, speak to the person",
 "flags": [ {"food": "f1", "level": "avoid"|"limit"|"ok", "about": "the condition, medicine or allergy, max 4 words", "why": "max 22 words", "swap": "a concrete alternative, max 14 words"} ],
 "good": ["what on this plate works well for them, max 10 words each"]}
At most 6 flags, worst first; at most 2 "good" items. "food" is the food id from the list. Plain language a patient understands. This is information, not medical advice."""

PROFILE_KEYS = ("id", "name", "age", "sex", "conditions", "medicines", "allergies", "intolerances", "diet", "goals", "notes")


def extract_json(txt):
    s = txt.find("{")
    if s < 0:
        return None
    depth = 0; in_str = False; esc = False
    for i in range(s, len(txt)):
        ch = txt[i]
        if in_str:
            if esc: esc = False
            elif ch == "\\": esc = True
            elif ch == '"': in_str = False
            continue
        if ch == '"': in_str = True
        elif ch == "{": depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(txt[s:i + 1])
                except Exception:
                    return None
    return None


class Job:
    def __init__(self):
        self.id = uuid.uuid4().hex[:16]
        self.events = []; self.cond = threading.Condition(); self.finished = False; self.t = time.time()

    def emit(self, **ev):
        with self.cond:
            ev["i"] = len(self.events); ev["el"] = round(time.time() - self.t, 2); self.events.append(ev)
            if ev["t"] in ("done", "error"):
                self.finished = True
            self.cond.notify_all()


JOBS = {}; JOBS_LOCK = threading.Lock(); QUEUE = []  # job ids waiting for the model


def call_model(job, step, base, key, model, system, user, max_tokens=MAXTOK):
    """One streamed chat call; forwards reasoning/content as job events; returns (content, usage, secs)."""
    req = {"model": model, "stream": True, "stream_options": {"include_usage": True}, "max_tokens": max_tokens,
           "temperature": 0.6, "top_p": 0.95, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    h = {"Content-Type": "application/json"}
    if key:
        h["Authorization"] = "Bearer " + key
    t0 = time.time(); out = []; usage = None; in_think = False; hold = ""
    buf = {"reasoning": "", "content": ""}; last = [time.time()]

    def flush(force=False):
        if force or time.time() - last[0] > 0.15:
            for k in ("reasoning", "content"):
                if buf[k]:
                    job.emit(t=k, step=step, d=buf[k]); buf[k] = ""
            last[0] = time.time()

    def push(kind, txt):
        if kind == "content":
            out.append(txt)
        buf[kind] += txt; flush()

    def content(txt):  # models that put reasoning in <think>...</think> inside the content
        nonlocal in_think, hold
        txt = hold + txt; hold = ""
        while txt:
            tag = "</think>" if in_think else "<think>"
            i = txt.find(tag)
            if i < 0:
                k = max((j for j in range(1, len(tag)) if txt.endswith(tag[:j])), default=0)
                piece, hold = (txt[:-k], txt[-k:]) if k else (txt, "")
                if piece:
                    push("reasoning" if in_think else "content", piece)
                return
            if txt[:i]:
                push("reasoning" if in_think else "content", txt[:i])
            in_think = not in_think; txt = txt[i + len(tag):]

    def open_stream():
        return urllib.request.urlopen(urllib.request.Request(base + "/chat/completions", data=json.dumps(req).encode(), headers=h), timeout=3600)
    try:
        f = open_stream()
    except urllib.error.HTTPError as e:
        if e.code not in (400, 422):
            raise
        req.pop("stream_options"); f = open_stream()  # some servers reject it; retry once without
    with f:
        for raw in f:
            line = raw.decode("utf-8", "ignore").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            j = json.loads(data)
            if j.get("usage"):
                usage = j["usage"]
            for ch in j.get("choices") or []:
                d = ch.get("delta") or {}
                rc = d.get("reasoning_content") or d.get("reasoning")
                if rc:
                    push("reasoning", rc)
                if d.get("content"):
                    content(d["content"])
    if hold and not in_think:
        push("content", hold)
    flush(True)
    return "".join(out), usage or {}, time.time() - t0


def run_job(job, people, image, foods, base, key, model):
    t0 = time.time(); tot = {"prompt_tokens": 0, "completion_tokens": 0}
    with JOBS_LOCK:
        QUEUE.append(job.id)
    try:
        while True:  # wait our turn for the model (one check at a time by default)
            with JOBS_LOCK:
                ahead = QUEUE.index(job.id)
            if ahead == 0 and GATE.acquire(timeout=2):
                break
            if ahead:
                job.emit(t="queued", ahead=ahead)
            time.sleep(2)
        with JOBS_LOCK:
            QUEUE.remove(job.id)
        try:
            # step 1: the plate
            if foods:
                plate = {"summary": "", "foods": foods, "caveats": [], "corrected": True}
                job.emit(t="step", step="plate", state="done"); job.emit(t="result", step="plate", data=plate)
            else:
                job.emit(t="step", step="plate", state="start")
                txt, u, secs = call_model(job, "plate", base, key, model, PLATE_SYSTEM,
                                          [{"type": "image_url", "image_url": {"url": image}}, {"type": "text", "text": "What is on this plate?"}])
                for k in tot: tot[k] += u.get(k) or 0
                job.emit(t="usage", step="plate", usage=u, secs=round(secs, 1))
                plate = extract_json(txt)
                if not plate or not isinstance(plate.get("foods"), list) or not plate["foods"]:
                    job.emit(t="step", step="plate", state="failed")
                    return job.emit(t="error", msg="The model's description of the plate was incomplete. Try again.")
                job.emit(t="result", step="plate", data=plate); job.emit(t="step", step="plate", state="done")
            foods_txt = json.dumps([{k: f.get(k) for k in ("id", "name", "portion", "seen", "nutrients", "corrected") if f.get(k) is not None}
                                    for f in plate["foods"]], indent=1)[:20000]
            note = ("The user corrected some foods (\"corrected\": true); trust these names and re-estimate nutrients for them.\n"
                    if foods else "")
            # step 2..: one person at a time
            for p in people:
                pid = p["id"]; job.emit(t="step", step=pid, state="start")
                prof = json.dumps({k: v for k, v in p.items() if k in PROFILE_KEYS}, indent=1)
                user = f"FOODS ON THE PLATE:\n{foods_txt}\n\n{note}PERSON:\n{prof}\n\nCan this person eat this?"
                if image and not foods:
                    user = [{"type": "image_url", "image_url": {"url": image}}, {"type": "text", "text": user}]
                txt, u, secs = call_model(job, pid, base, key, model, PERSON_SYSTEM, user)
                for k in tot: tot[k] += u.get(k) or 0
                job.emit(t="usage", step=pid, usage=u, secs=round(secs, 1))
                r = extract_json(txt)
                if not r or not r.get("verdict"):
                    job.emit(t="step", step=pid, state="failed"); continue
                job.emit(t="result", step=pid, data=r); job.emit(t="step", step=pid, state="done")
            job.emit(t="done", secs=round(time.time() - t0, 1), usage=tot, model=model)
        finally:
            GATE.release()
    except urllib.error.HTTPError as e:
        job.emit(t="error", msg=f"model endpoint HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:300]}")
    except Exception as e:
        job.emit(t="error", msg=f"{type(e).__name__}: {str(e)[:300]}")
    finally:
        with JOBS_LOCK:
            if job.id in QUEUE:
                QUEUE.remove(job.id)
            for k in [k for k, j in JOBS.items() if j.finished and time.time() - j.t > JOB_TTL]:
                del JOBS[k]


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=HERE, **k)

    def log_message(self, format, *args):
        pass

    def end_headers(self):
        if self.command == "GET":
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/meta":
            return self._json({"model": MODEL if BASE else "", "hw": HW, "has_default": bool(BASE), "allow_client": ALLOW_CLIENT})
        if u.path.startswith("/api/job/"):
            return self._follow(u.path[len("/api/job/"):], int((urllib.parse.parse_qs(u.query).get("from") or ["0"])[0] or 0))
        if self.path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def _follow(self, jid, i):
        job = JOBS.get(jid)
        if not job:
            return self.send_error(404, "unknown or expired job")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no"); self.end_headers()
        try:
            while True:
                with job.cond:
                    if i >= len(job.events) and not job.finished:
                        job.cond.wait(timeout=10)
                    batch = job.events[i:]; fin = job.finished
                if batch:
                    self.wfile.write(b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in batch)); i += len(batch)
                else:
                    # keep proxies from closing an idle stream; "el" lets the page keep its step clocks right
                    self.wfile.write(b"data: " + json.dumps({"t": "ping", "el": round(time.time() - job.t, 2)}).encode() + b"\n\n")
                self.wfile.flush()
                if fin and i >= len(job.events):
                    return
        except (BrokenPipeError, ConnectionResetError):
            return  # page went away; the job keeps running

    def _json(self, o, code=200):
        b = json.dumps(o).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _endpoint(self, body):
        """(base, key, model) from the page if allowed and given, else the server defaults."""
        ep = body.get("endpoint") if ALLOW_CLIENT and isinstance(body.get("endpoint"), dict) else {}
        base = str(ep.get("base_url") or "").strip().rstrip("/") or BASE
        key = str(ep.get("api_key") or "").strip() if ep.get("base_url") else KEY
        model = str(ep.get("model") or "").strip() or MODEL
        if not base:
            raise ValueError("No model endpoint set. Open Settings and enter an OpenAI-compatible base URL.")
        if not base.startswith(("http://", "https://")):
            raise ValueError("Base URL must start with http:// or https://")
        if base.endswith("/chat/completions"):
            base = base[: -len("/chat/completions")]
        return base, key, model

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n < 16_000_000:
            raise ValueError("bad length")
        return json.loads(self.rfile.read(n))

    def do_POST(self):
        if self.path == "/api/models":
            try:
                base, key, _ = self._endpoint(self._body())
                h = {"Authorization": "Bearer " + key} if key else {}
                with urllib.request.urlopen(urllib.request.Request(base + "/models", headers=h), timeout=20) as f:
                    j = json.load(f)
                ids = sorted({m.get("id") for m in (j.get("data") or j.get("models") or []) if isinstance(m, dict) and m.get("id")})
                return self._json({"models": ids})
            except urllib.error.HTTPError as e:
                return self._json({"error": f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:200]}"})
            except Exception as e:
                return self._json({"error": f"{type(e).__name__}: {str(e)[:200]}"})
        if self.path != "/api/check":
            return self.send_error(404)
        try:
            body = self._body()
            people = body.get("people")
            assert isinstance(people, list) and 1 <= len(people) <= 3 and all(isinstance(x, dict) and x.get("id") for x in people)
            img = body.get("image"); foods = body.get("foods")
            assert (isinstance(img, str) and img.startswith("data:image/")) or (isinstance(foods, list) and foods)
        except Exception:
            return self._json({"error": "expected JSON {people: [...], image: data-URL} or {people, foods}"}, 400)
        try:
            base, key, model = self._endpoint(body)
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        job = Job()
        with JOBS_LOCK:
            JOBS[job.id] = job
        threading.Thread(target=run_job, args=(job, people, img if not foods else None, foods, base, key, model), daemon=True).start()
        return self._json({"job": job.id})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8777"))
    print(f"Can I Eat This? on http://127.0.0.1:{port}  default endpoint={BASE or '(none: set one in the page)'}  model={MODEL}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
