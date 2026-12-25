"""同じ課題を「Claude だけ」と「連携」で行い、合格率・Claude の使用量・時間を比べる。Claude の枠を使う。

  python bench/hybrid.py --tasks fix-daily add-jobs data-prices [--arms claude hybrid] [--model opus] [--run hybrid]
どちらにも同じ仕様(TASK.md)と同じテスト(test.py)を渡し、最後に元のテストで採点し直す。結果は results/<run>/results.jsonl。
使用量は、Claude Code が返す金額換算(API の料金で計算した値。プランの請求ではない)と、トークン数の両方を記録する。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "scripts")]
from config import Config  # noqa: E402
from sandbox import run_test  # noqa: E402
from tasks_other import TASKS  # noqa: E402

DELEGATE = (ROOT / "scripts" / "delegate.py").as_posix()
CHECK = f"""import sys
sys.path.insert(0, {HERE.as_posix()!r})
from pathlib import Path
from sandbox import run_test
d = Path(__file__).resolve().parent / (sys.argv[1] if len(sys.argv) > 1 else ".")
ok, out = run_test("py", d, (d / "test.py").read_text(encoding="utf-8"))
print(out[-1500:])
sys.exit(not ok)
"""
PROMPTS = {
    "claude": "TASK.md の作業をしてください。確認は `python check.py`(test.py を隔離した環境で動かします)。test.py と check.py は変えないでください。"
              "合格したら、何をしたかを2文以内で答えて終わってください。",
    "hybrid": "TASK.md の作業を、ローカル LLM に任せてください。自分では先にファイルを読まず、次のコマンドをそのまま実行します(数分かかります)。\n"
              f'python {DELEGATE} code "TASK.md を読んで、その作業をする" --dir . --test "python -B test.py" --protect "test.py" --protect "TASK.md" --protect "check.py"\n'
              "「合格」なら、テスト済みでファイルにも反映されています。中身は読み直さず、結果を2文以内で答えて終わってください。\n"
              "「不合格」か環境の失敗なら、自分でファイルを読んで直し、`python check.py` で確認してください。test.py と check.py は変えないでください。",
}
TOGETHER = {   # 全課題を1回の会話で頼む。{ids} はフォルダ名の並び
    "claude": "フォルダ {ids} に、それぞれ別の作業があります。順番に、各フォルダの TASK.md の作業をしてください。確認は `python check.py フォルダ名`"
              "(test.py を隔離した環境で動かします)。test.py と check.py は変えないでください。全部合格したら、結果を3文以内で答えて終わってください。",
    "hybrid": "フォルダ {ids} の作業を、ローカル LLM に任せてください。自分では先にファイルを読まず、次のコマンドを1回の Bash でそのまま実行します(数分かかります)。\n{cmds}\n"
              "「合格」なら、テスト済みでファイルにも反映されています。中身は読み直さず、結果を3文以内で答えて終わってください。\n"
              "「不合格」か環境の失敗のものだけ、自分でファイルを読んで直し、`python check.py フォルダ名` で確認してください。test.py と check.py は変えないでください。",
}
# 伝えないと、断られるコマンドを試して書き直し、「Claude だけ」の使用量が増えて不公平になる
LIMITS = "\n使えるのは Read・Edit・Write と、上に書いた python のコマンドだけです。ほかのコマンドや、つなげたコマンドは断られます。"
ALLOW = ["Read", "Edit", "Write", "Bash(python check.py)", "Bash(python check.py *)", f"Bash(python {DELEGATE} *)"]


def one(tasks, arm, model, base):
    """tasks が2つ以上なら、課題ごとのフォルダに分けて、1回の会話で頼む。"""
    name = "+".join(t["id"] for t in tasks)
    work = base / f"{arm}-{name}-{int(time.time())}"
    dirs = {t["id"]: work / t["id"] if len(tasks) > 1 else work for t in tasks}
    for t in tasks:
        dirs[t["id"]].mkdir(parents=True)
        for n, s in {**t["files"], "TASK.md": t["prompt"], "test.py": t["test"]}.items():
            (dirs[t["id"]] / n).write_text(s, encoding="utf-8", newline="\n")
    (work / "check.py").write_text(CHECK, encoding="utf-8", newline="\n")
    prompt = PROMPTS[arm] if len(tasks) == 1 else TOGETHER[arm].format(ids="、".join(dirs), cmds="\n".join(
        f'python {DELEGATE} code "TASK.md を読んで、その作業をする" --dir {i} --test "python -B test.py" --protect "test.py" --protect "TASK.md"' for i in dirs))
    env = {**os.environ, "BASH_DEFAULT_TIMEOUT_MS": "1500000", "BASH_MAX_TIMEOUT_MS": "1500000", "PYTHONUTF8": "1"}
    for k in [k for k in env if k.startswith("CLAUDE")]:   # 親の Claude Code の設定を引き継がない
        del env[k]
    cmd = [shutil.which("claude"), "-p", "--output-format", "json", "--model", model, "--tools", "Read,Edit,Write,Bash",
           "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence", "--allowedTools", *ALLOW]
    t0 = time.time()
    p = subprocess.run(cmd, cwd=work, env=env, input=prompt + LIMITS, capture_output=True, text=True, encoding="utf-8", timeout=3600)
    rec = {"task": name, "arm": arm, "model": model, "seconds": round(time.time() - t0, 1), "work": str(work)}
    try:
        d = json.loads(p.stdout)
    except ValueError:
        return {**rec, "error": (p.stdout + p.stderr)[-600:]}
    each = {t["id"]: run_test("py", dirs[t["id"]], t["test"]) for t in tasks}
    return {**rec, "ok": all(ok for ok, _ in each.values()), "each": {i: ok for i, (ok, _) in each.items()}, "note": " / ".join(o[-300:] for _, o in each.values()), "cost": d.get("total_cost_usd"), "turns": d.get("num_turns"), "usage": d.get("usage"),
            "by_model": d.get("modelUsage"), "denied": d.get("permission_denials"), "answer": (d.get("result") or "")[:600]}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tasks", nargs="+", required=True)
    p.add_argument("--arms", nargs="+", default=["claude", "hybrid"], choices=list(PROMPTS))
    p.add_argument("--together", action="store_true", help="全課題を1回の会話で頼む")
    p.add_argument("--model", default="opus")
    p.add_argument("--run", default="hybrid")
    a = p.parse_args()
    out = ROOT / "results" / a.run / "results.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    base = Path(Config().raw["agents"]["home_dir"]).parent / "hybrid"
    by = {t["id"]: t for t in TASKS if t["kind"] == "code" and t["lang"] == "py"}
    for tids in [a.tasks] if a.together else [[t] for t in a.tasks]:
        for arm in a.arms:
            tid = "+".join(tids)
            r = one([by[t] for t in tids], arm, a.model, base)
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
            u = r.get("usage") or {}
            print(f"{tid} {arm}: " + (f"エラー {r['error'][-200:]}" if "error" in r else
                  f"{'合格' if r['ok'] else '不合格'} {r['seconds']:.0f}秒 ${r['cost']:.4f} {r['turns']}ターン 出力 {u.get('output_tokens')} "
                  f"入力 {u.get('input_tokens')}+書{u.get('cache_creation_input_tokens')}+読{u.get('cache_read_input_tokens')}"), flush=True)


if __name__ == "__main__":
    main()
