"""設定だけで速くなるかの比較。長い会話を続ける・別の会話へ移る・戻る、の3場面を llama.cpp で測る。

  python bench/cache_speed.py                 # 全構成を2周(各周2回)。続きから再開する
  python bench/cache_speed.py --only 指定なし,cram0
  python bench/cache_speed.py --report        # 集計だけ
"""
import argparse
import contextlib
import json
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from check import VramPeak, vram_mib  # noqa: E402
from config import Config  # noqa: E402
from serve import running  # noqa: E402

OUT = ROOT / "results/cache-speed"
DRAFT = "F:/llm/strata/models/models/glimmer/dflash-Muse-Glimmer-1.5-30B-Q4_K.gguf"
SPEC = ["--spec-type", "draft-dflash2,ngram-mod", "--spec-draft-model", DRAFT, "--spec-draft-n-max", "8"]
CONFIGS = {
    "指定なし": [],
    "cram8192": ["--cache-ram", "8192"],
    "cram2048": ["--cache-ram", "2048"],
    "cram0": ["--cache-ram", "0"],
    "kv-q8": ["-ctk", "q8_0", "-ctv", "q8_0"],
    "kv-q4": ["-ctk", "q4_0", "-ctv", "q4_0"],
    "ub1024": ["-b", "2048", "-ub", "1024"],
    "ub2048": ["-b", "2048", "-ub", "2048"],
    "cms2048": ["--checkpoint-min-step", "2048"],
    "下書き": SPEC,
    "下書き+kv-q8": [*SPEC, "-ctk", "q8_0", "-ctv", "q8_0"],
}
# 普段のタブと同じ起動のしかた(local_mode/hub.py)に、エンジンの引数を足したり差し替えたりする
STRATA = {
    "Strata(今の設定)": {},
    "Strata chunk512": {"--prefill-chunk": "512"},
    "Strata chunk1024": {"--prefill-chunk": "1024"},
    "Strata 下書き4": {"--draft-k": "4"},
    "Strata 下書き15": {"--draft-k": "15"},
    "Strata kv-q4": {"--kv": "q4_0"},
    "Strata swa-q8": {"--kv-swa": "q8_0"},
    "Strata chunk512+swa-q8": {"--prefill-chunk": "512", "--kv-swa": "q8_0"},
    "Strata chunk512+swa-q8+40K": {"--prefill-chunk": "512", "--kv-swa": "q8_0", "--ctx": "40960"},
    "Strata cpu-ffn2": {"--cpu-ffn": "2"},
    "Strata 下書きなし": {"--draft": None},
    "Strata 下書きなし+chunk1024": {"--draft": None, "--prefill-chunk": "1024"},
    "Strata 枠2": {"--parallel": "2"},
    "Strata 枠2 chunk512": {"--parallel": "2", "--prefill-chunk": "512"},
}
STRATA_PORT = 8092
STEPS = ["初回", "続き", "別の会話", "戻る"]


def corpus(files, chars):
    text = "\n\n".join(f"# {f}\n" + (ROOT / f).read_text(encoding="utf-8") for f in files)
    assert len(text) >= chars, (files, len(text))
    return text[:chars]


def ask(url, messages, seed, d):
    body = {"messages": messages, "stream": True, "stream_options": {"include_usage": True}, "max_tokens": 1500, "seed": seed,
            "cache_prompt": True, "reasoning_effort": "low", **{k: d[k] for k in ("temperature", "top_p", "top_k", "min_p")}}
    req = urllib.request.Request(url + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0, first, last, answer, usage, timings, end = time.perf_counter(), None, None, "", {}, {}, None
    with urllib.request.urlopen(req, timeout=60) as r:
        for line in r:
            if time.perf_counter() - t0 > 90:
                raise TimeoutError("90秒たっても答えが終わらない")
            if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]":
                continue
            m = json.loads(line[6:])
            if "error" in m:
                raise RuntimeError(m["error"])
            usage, timings = m.get("usage") or usage, m.get("timings") or timings
            for c in m.get("choices", []):
                end = c.get("finish_reason") or end
                delta = c.get("delta", {})
                if delta.get("content") or delta.get("reasoning_content"):
                    last = time.perf_counter()
                    first = first or last
                    answer += delta.get("content") or ""
    n = usage.get("completion_tokens", 0)
    return {"ttft_s": first - t0, "total_s": last - t0, "tokens": n, "tps": (n - 1) / (last - first) if last > first else None,
            "prompt": usage.get("prompt_tokens"), "reused": timings.get("cache_n", (usage.get("prompt_tokens_details") or {}).get("cached_tokens")), "read": timings.get("prompt_n"), "finish": end, "answer": answer}


def scenario(url, d, seed, docs, long=False):
    """答えの番号は回ごとに変える。先頭も変わるので、前の回の記憶は使えない。"""
    def talk(doc, key):
        half = len(doc) // 2
        return [{"role": "user", "content": f"資料番号 {seed}-{key}\n\n{doc[:half]}\n\n【確認番号は {key} です】\n\n{doc[half:]}\n\n"
                 "この資料の確認番号を最初の行に書き、そのあと内容を300字程度で説明してください。"}]

    def turn(step, msgs, want):
        r = ask(url, msgs, seed, d)
        msgs.append({"role": "assistant", "content": r["answer"]})
        r.update(step=step, seed=seed, ok=r["finish"] == "stop" and str(want) in r["answer"])
        print(f"  {step}: 入力 {r['prompt']}(再利用 {r['reused']}) 最初 {r['ttft_s']:.2f}s / {r['tps'] or 0:.1f} token/s / {'○' if r['ok'] else '×'}", flush=True)
        return r

    kx, ky = 40000 + seed * 7, 70000 + seed * 11
    x, y = talk(docs[0], kx), talk(docs[1], ky)
    rows = [turn("初回", x, kx)]
    again = "確認番号をもう一度最初の行に書き、そのあと資料の要点を箇条書きで5つ挙げてください。"
    x.append({"role": "user", "content": again})
    rows.append(turn("続き", x, kx))
    if long:      # 文脈がほぼ埋まったときの速さだけを見る
        return rows
    rows.append(turn("別の会話", y, ky))
    x.append({"role": "user", "content": again.replace("要点", "注意点")})
    rows.append(turn("戻る", x, kx))
    return rows


@contextlib.contextmanager
def strata(cfg, m, change, name):
    sys.path.insert(0, str(ROOT / "local_mode"))
    from hub import strata_command
    lm = cfg.raw["local_mode"]
    conf = {**lm, **lm["strata"], "work_dir": "F:/llm/strata/bench"}      # 普段のタブの起動設定と記録には触らない
    m.settings.update(reasoning_effort=conf["reasoning_effort"], ctx=conf["ctx"])
    cfg.server["port"] = STRATA_PORT
    cmd, extra = strata_command(cfg, m, conf)
    path = Path(conf["work_dir"]) / "local-mode.json"
    run = json.loads(path.read_text(encoding="utf-8"))
    log = Path(conf["work_dir"]) / "cache-speed.engine.log"
    log.unlink(missing_ok=True)
    run["log"] = str(log)
    for k, v in change.items():
        if v is None:      # その引数を外す
            i = run["args"].index(k)
            del run["args"][i:i + 2]
            run.pop("glimmer_draft", None)
        elif k in run["args"]:
            run["args"][run["args"].index(k) + 1] = v
        else:
            run["args"] += [k, v]
        if k == "--parallel":      # 受付側の枠の数もそろえる
            cmd[cmd.index(k) + 1] = v
    path.write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
    url, t0 = f"http://127.0.0.1:{STRATA_PORT}", time.perf_counter()
    with (OUT / f"{name}.server.log").open("wb") as f:
        proc = subprocess.Popen(cmd, **extra, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
        try:
            while True:
                if proc.poll() is not None or time.perf_counter() - t0 > 90:
                    raise RuntimeError("Strata が起動しません")
                with contextlib.suppress(OSError):
                    with urllib.request.urlopen(url + "/v1/models", timeout=2) as r:
                        if json.load(r)["data"][0].get("status", {}).get("value", "loaded") == "loaded" and log.exists() and "ready: arch" in log.read_text("utf-8", "replace"):
                            break
                time.sleep(0.5)
            yield url, time.perf_counter() - t0, log
        finally:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)   # 自分で起動したものだけ
            proc.wait()
            time.sleep(2)


@contextlib.contextmanager
def llama(cfg, m):
    with running(cfg, m) as (load, log):
        yield cfg.base_url, load, log


def report():
    data = {}
    for f in sorted(OUT.glob("*.json")):
        j = json.loads(f.read_text(encoding="utf-8"))
        data.setdefault(j["config"], []).append(j)
    print("最初の文字までの秒数は中央値(幅)。\n\n| 構成 | 回数 | " + " | ".join(STEPS) + " | 出力 token/s | 正答 | VRAM 最大 |\n|" + "---|" * (len(STEPS) + 5))
    for c in [c for c in [*CONFIGS, *STRATA] if c in data]:
        rows = [r for j in data[c] for r in j["rows"]]
        cells = []
        for s in STEPS:
            v = [r["ttft_s"] for r in rows if r["step"] == s]
            cells.append(f"{statistics.median(v):.1f}({min(v):.1f}〜{max(v):.1f})")
        t = [r["tps"] for r in rows if r["tps"]]
        print(f"| {c} | {len(rows) // len(STEPS)} | " + " | ".join(cells) + f" | {statistics.median(t):.1f}({min(t):.1f}〜{max(t):.1f}) | "
              f"{sum(r['ok'] for r in rows)}/{len(rows)} | {max(j['vram_peak'] for j in data[c]):,} |")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", default="chips-iq3m")
    p.add_argument("--ctx", type=int, default=65536)
    p.add_argument("--only")
    p.add_argument("--passes", type=int, default=2)
    p.add_argument("--reps", type=int, default=2)
    p.add_argument("--long", action="store_true", help="約4万トークンの資料で「初回」と「続き」だけを測る")
    p.add_argument("--out", help="結果の置き場を results/<名前> に変える")
    p.add_argument("--report", action="store_true")
    a = p.parse_args()
    global OUT
    if a.long:
        OUT = ROOT / "results/cache-speed-long"
        STEPS[2:] = []
    if a.out:
        OUT = ROOT / "results" / a.out
    OUT.mkdir(exist_ok=True)
    if a.report:
        return report()
    names = a.only.split(",") if a.only else [*CONFIGS, *STRATA]
    docs = [corpus(["docs/local-mode.md", "docs/browser-plan.md", "docs/harness-usage.md", "docs/claude-local-plan.md", "local_mode/hub.py", "bench/run.py", "scripts/research.py"], 36000),
            corpus(["docs/word-analysis.md", "docs/stock-agent-plan.md", "docs/stock-backtest.md", "docs/word-analysis-plan.md", "docs/local-llm-harness.md", "local_mode/sandbox.py", "bench/hybrid.py", "bench/browser_tasks.py"], 36000)]
    if a.long:
        docs = [corpus(["docs/local-mode.md", "docs/browser-plan.md", "docs/harness-usage.md", "docs/claude-local-plan.md", "local_mode/hub.py", "bench/run.py", "scripts/research.py",
                        "scripts/delegate.py", "bench/hybrid.py", "bench/browser_tasks.py", "local_mode/sandbox.py", "docs/local-llm-harness.md", "bench/tasks_code.py"], 112000)] * 2
    for n in range(a.passes):
        for name in names if n % 2 == 0 else names[::-1]:      # 2周目は逆順にして、時間による偏りを散らす
            out = OUT / f"{name}-{n}.json"
            if out.exists():
                continue
            cfg = Config()
            m = cfg.model(a.model)
            m.settings.update(ctx=a.ctx, mmproj_gpu=False, extra_args=CONFIGS.get(name, []))
            before = vram_mib()
            print(f"[{name} {n + 1}周目] 開始前の VRAM {before} MiB", flush=True)
            try:
                with VramPeak() as v, (strata(cfg, m, STRATA[name], f"{name}-{n}") if name in STRATA else llama(cfg, m)) as (url, load, log):
                    ask(url, [{"role": "user", "content": "こんにちは"}], 1, m.settings)
                    rows = [r for i in range(a.reps) for r in scenario(url, m.settings, 100 + n * a.reps + i, docs, a.long)]
            except Exception as e:
                print(f"  失敗: {type(e).__name__}: {e}", flush=True)
                with (OUT / "failures.txt").open("a", encoding="utf-8") as f:
                    f.write(f"{name} {n + 1}周目: {type(e).__name__}: {e}\n")
                continue
            finally:
                shutil.copy("F:/llm/strata/bench/cache-speed.engine.log" if name in STRATA else ROOT / "results" / f"server-{m.name}.log", OUT / f"{name}-{n}.log")
            out.write_text(json.dumps({"config": name, "extra": CONFIGS.get(name) or STRATA.get(name, []), "ctx": m.settings["ctx"], "load_s": load, "vram_before": before,
                                       "vram_peak": v.peak, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    report()


if __name__ == "__main__":
    main()
