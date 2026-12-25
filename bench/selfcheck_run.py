"""run.py の通し確認。GPU もモデルも使わず、1回目は間違え、2回目に模範解答を書く模擬サーバーで動かす。"""
import contextlib
import json
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "scripts")]
import run  # noqa: E402
from config import ROOT, Config  # noqa: E402

BY = {t["id"]: t for t in run.TASKS}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'{"object":"list","data":[]}')

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        flat = json.dumps(req["messages"], ensure_ascii=False)
        t = next(t for t in run.TASKS if json.dumps(t["prompt"][:40], ensure_ascii=False)[1:-1] in flat)
        retry = "条件を満たしていませんでした" in flat
        msg = {"role": "assistant", "content": "終わりました"}
        if "answer" in t:
            msg["content"] = "```json\n" + json.dumps(t["answer"], ensure_ascii=False) + "\n```"
        elif req.get("tools") and req["messages"][-1]["role"] == "user":
            if t["kind"] == "review":
                files = {"review.json": json.dumps([{"function": b, "problem": "x"} for b in t["bugs"]])}
            elif t["kind"] == "write":
                files = {"answer.txt": "だめな答え"}
            else:
                files = t["solution"] if retry else {next(iter(t["solution"])): "broken("}
            msg = {"role": "assistant", "content": None, "tool_calls": [{"index": i, "id": f"c{i}{retry}", "type": "function", "function": {
                "name": "write", "arguments": json.dumps({"path": n, "content": s})}} for i, (n, s) in enumerate(files.items())]}
        head = {"id": "x", "created": 1, "model": "m", "object": "chat.completion.chunk", "usage": {"prompt_tokens": 9, "completion_tokens": 9, "total_tokens": 18}}
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        for c in ({"delta": msg, "finish_reason": None}, {"delta": {}, "finish_reason": "tool_calls" if msg.get("tool_calls") else "stop"}):
            self.wfile.write(b"data: " + json.dumps({**head, "choices": [{"index": 0, **c}]}).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()


class FakeConfig(Config):
    def __init__(self):
        super().__init__()
        self.base_url = f"http://127.0.0.1:{srv.server_address[1]}"


@contextlib.contextmanager
def fake_running(cfg, m):
    yield 0, None


run.Config, run.running = FakeConfig, fake_running
out = ROOT / "results" / "selfcheck"
shutil.rmtree(out, ignore_errors=True)
ids = ["fix-nan", "add-undo", "review-state", "write-mail", "trade-size", "img-table"]
sys.argv = ["run.py", "--run", "selfcheck", "--rounds", "1", "--models", "chips-iq3m", "--only", *ids]
run.main()
n = len((out / "results.jsonl").read_text(encoding="utf-8").splitlines())
run.main()   # 再開: 済んだ課題は動かさない
rows = [json.loads(l) for l in (out / "results.jsonl").read_text(encoding="utf-8").splitlines()]
got = {r["task"]: [x["ok"] for x in r.get("tries", [])] or r["error"] for r in rows}
print(json.dumps(got, ensure_ascii=False, indent=1))
want = {"fix-nan": [False, True], "add-undo": [False, True], "review-state": [True], "write-mail": [False] * 3, "trade-size": [True], "img-table": [True]}
assert got == want and n == len(rows) == len(ids), "通し確認に失敗"
print("通し確認 OK")
shutil.rmtree(out)
