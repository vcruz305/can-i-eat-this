"""Tiny fake OpenAI-compatible vision server for tests.
Streams reasoning (as reasoning_content, or inside <think> tags with THINK_TAGS=1), then a fixture answer:
the plate step gets fixtures/plate.json, a person step gets fixtures/person-<id>.json (or a generic answer).
usage: fake_openai.py <port> [fixtures-dir]   env: SLOW=<seconds of reasoning per step, default 3>"""
import json, os, re, sys, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

FIX = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fixtures")
SLOW = float(os.environ.get("SLOW", "3"))


def fixture(name, default):
    try:
        return json.load(open(os.path.join(FIX, name)))
    except Exception:
        return default


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.endswith("/models"):
            ok = self.headers.get("Authorization") == "Bearer test-key"
            b = json.dumps({"data": [{"id": "lingsante-3.1-air-vl"}, {"id": "other-model"}]} if ok else {"error": "no key"}).encode()
            self.send_response(200 if ok else 401); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "stream_options" in body and os.environ.get("REJECT_STREAM_OPTIONS"):
            self.send_response(400); self.end_headers(); self.wfile.write(b'{"error":"unknown field stream_options"}'); return
        system = body["messages"][0]["content"]; user = body["messages"][1]["content"]
        text = user if isinstance(user, str) else " ".join(p.get("text", "") for p in user if p.get("type") == "text")
        has_img = not isinstance(user, str) and any(p.get("type") == "image_url" for p in user)
        if "the eyes of" in system:
            ans = fixture("plate.json", {"summary": "A test plate", "foods": [{"id": "f1", "name": "toast", "portion": "1 slice", "confidence": "high", "seen": "", "nutrients": {"kcal": 80}}], "caveats": []})
            thought = "Let me look at the plate. I see several pieces. The orange ones look like salmon. "
            step = "plate"
        else:
            pid = re.search(r'"id":\s*"([^"]+)"', text.split("PERSON:")[-1]).group(1)
            ans = fixture(f"person-{pid}.json", {"verdict": "yes", "headline": f"Fine for {pid}.", "flags": [], "good": ["balanced"]})
            thought = f"Now checking {pid}. Their conditions matter here. Carbs first, then sodium, then allergies. "
            step = pid
        print(f"REQ step={step} image={has_img} model={body['model']} auth={self.headers.get('Authorization')}", flush=True)
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        words = (thought * 6).split(" ")
        tags = os.environ.get("THINK_TAGS")
        if tags:
            self._send({"content": "<thi"}); self._send({"content": "nk>"})
        for w in words:
            self._send({"content": w + " "} if tags else {"reasoning_content": w + " "}); time.sleep(SLOW / len(words))
        if tags:
            self._send({"content": "</th"}); self._send({"content": "ink>"})
        a = json.dumps(ans)
        for i in range(0, len(a), 30):
            self._send({"content": a[i:i + 30]}); time.sleep(0.01)
        self.wfile.write(b"data: " + json.dumps({"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 200}}).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()

    def _send(self, delta):
        self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": delta}]}).encode() + b"\n\n"); self.wfile.flush()


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
