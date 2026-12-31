"""動作確認。サーバーを起動し、文章1問と画像1枚を送り、答えと速度と VRAM を results/ に残す。
Mac は VRAM がないので、代わりに PC 全体のメモリ使用量を memory_mib に残す。"""
import base64
import json
import mimetypes
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from config import ROOT, Config, parser
from osdep import SHARED_MEMORY_METHOD, gpu_memory_mib, host_info, is_mac, shared_memory_mib
from serve import running

TEXT = "日本で一番高い山の名前と標高を、1文で答えてください。"
IMAGE_Q = "この画像に書かれている文字をすべて書き出し、描かれている図形の色と形も答えてください。"


vram_mib = gpu_memory_mib      # Mac では None


def larger(a, b):
    """取れなかった値(None)は、0 にせず無視する。"""
    return max((x for x in (a, b) if x is not None), default=None)


class VramPeak:
    """0.5秒ごとに GPU 全体の使用量を見て、最大値を残す。Mac では PC 全体のメモリ使用量を shared_peak に残す。"""
    def __enter__(self):
        self.peak, self._stop = vram_mib(), threading.Event()
        self.shared_peak = shared_memory_mib()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()
        return self

    def _loop(self):
        while not self._stop.wait(0.5):
            self.peak = larger(self.peak, vram_mib())
            self.shared_peak = larger(self.shared_peak, shared_memory_mib())

    def __exit__(self, *_):
        self._stop.set()
        self._t.join()


def ask(base_url, text, image=None, max_tokens=4096):
    content = [{"type": "text", "text": text}]
    if image:
        mime = mimetypes.guess_type(image)[0] or "image/png"
        b64 = base64.b64encode(Path(image).read_bytes()).decode()
        content.insert(0, {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
    body = {"messages": [{"role": "user", "content": content}], "stream": True,
            "max_tokens": max_tokens, "cache_prompt": False}
    req = urllib.request.Request(base_url + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    r = {"answer": "", "reasoning": "", "first_token_s": None, "first_answer_s": None,
         "finish_reason": None, "timings": None}
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=1800) as resp:
        for line in resp:
            if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]":
                continue
            d = json.loads(line[6:])
            if "error" in d:
                raise RuntimeError(d["error"])
            r["timings"] = d.get("timings") or r["timings"]
            for c in d.get("choices", []):
                r["finish_reason"] = c.get("finish_reason") or r["finish_reason"]
                for src, dst in (("reasoning_content", "reasoning"), ("content", "answer")):
                    if piece := c["delta"].get(src):
                        now = time.perf_counter() - t0
                        r["first_token_s"] = r["first_token_s"] or now
                        if dst == "answer":
                            r["first_answer_s"] = r["first_answer_s"] or now
                        r[dst] += piece
    r["total_s"] = time.perf_counter() - t0
    return r


def main():
    p = parser(__doc__)
    p.add_argument("--image", default=str(ROOT / "images" / "check.png"))
    args = p.parse_args()
    cfg = Config()
    m = cfg.model(args.model)
    before, shared_before = vram_mib(), shared_memory_mib()
    results = {}
    with VramPeak() as v, running(cfg, m) as (load_s, log):
        loaded, shared_loaded = vram_mib(), shared_memory_mib()
        # 初回だけ遅い分を計測に混ぜないため、短い1問を先に流す
        ask(cfg.base_url, "こんにちは", max_tokens=16)
        cases = {"text": (TEXT, None)}
        if m.mmproj:
            cases["image"] = (IMAGE_Q, args.image)
        for name, (q, img) in cases.items():
            r = results[name] = ask(cfg.base_url, q, img)
            t = r["timings"] or {}
            print(f"\n[{name}] {q}\n{r['answer'].strip() or '(答えなし)'}\n"
                  f"  最初のトークン {r['first_token_s'] or 0:.2f}s / 答えの開始 {r['first_answer_s'] or 0:.2f}s"
                  f" / 全体 {r['total_s']:.2f}s / 生成 {t.get('predicted_per_second', 0):.1f} token/s"
                  f" ({t.get('predicted_n')} token) / 終了理由 {r['finish_reason']}", flush=True)
    out = {"time": datetime.now().isoformat(timespec="seconds"), "model": m.name,
           "llama": cfg.llama["version"], "host": host_info(), "settings": m.settings, "load_s": load_s,
           "vram_mib": {"before": before, "loaded": loaded, "peak": v.peak}, "results": results}
    memory = f"VRAM 起動前 {before} → 読み込み後 {loaded} → 最大 {v.peak} MiB"
    if is_mac():    # VRAM とは別の指標なので、別の名前で残す
        out["memory_mib"] = {"method": SHARED_MEMORY_METHOD, "before": shared_before, "loaded": shared_loaded, "peak": v.shared_peak}
        memory = f"共有メモリ(PC 全体) 起動前 {shared_before} → 読み込み後 {shared_loaded} → 最大 {v.shared_peak} MiB"
    path = ROOT / "results" / f"check-{m.name}-{'mac-' if is_mac() else ''}{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n起動 {load_s:.1f}s / {memory}\n保存: {path}")
    bad = [n for n, r in results.items() if not r["answer"].strip() or r["finish_reason"] != "stop"]
    if bad:
        raise SystemExit(f"失敗: 答えが最後まで返らなかった項目 {bad}")


if __name__ == "__main__":
    main()
