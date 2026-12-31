"""課題を2つのモデルに解かせ、自動で採点する。途中で止めても、同じコマンドで続きから動く。

  python bench/run.py                       全部(2周)
  python bench/run.py --only fix-pager --rounds 1 --models chips-iq3m
止めるとき: Ctrl+C か、bench/STOP というファイルを作る(今の課題が終わったら止まる)
"""
import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "scripts")]
from agent import prepare  # noqa: E402
from check import ask  # noqa: E402
from config import ROOT, Config  # noqa: E402
from netguard import NetGuard  # noqa: E402
from osdep import hide_home, host_info, kill_tree, other_os, result_name, start_docker  # noqa: E402
from report import build  # noqa: E402
from sandbox import run_test  # noqa: E402
from serve import running  # noqa: E402
from tasks_other import TASKS, grade_image, grade_review, grade_text, parse_json  # noqa: E402

STOP = HERE / "STOP"
ATTEMPTS = 3
# 深く考えさせると長くかかる。打ち切りを「できない」と数えないよう、上限を広げる: 1課題の秒数、1回の答えのトークン数
LIMITS = {"low": (900, 16000), "medium": (900, 16000), "high": (1800, 32000), "xhigh": (2700, 40000)}


def say(t):
    print(f"[{datetime.now():%H:%M:%S}] {t}", flush=True)


def read(p):
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


class Coder:
    """OpenCode に作業フォルダの中だけで作業させる。外部通信とコマンド実行は不可。"""

    def __init__(self, cfg, m, work, guard):
        opt = SimpleNamespace(web=False, shell=False, ctx=m.settings["ctx"], prompt=["x"])
        cmd, self.env = prepare(cfg, "opencode", m, cfg.base_url, guard.url, opt)
        conf = Path(self.env["XDG_CONFIG_HOME"]) / "opencode/opencode.json"
        d = json.loads(conf.read_text(encoding="utf-8"))
        self.cap, out = LIMITS[m.settings["reasoning_effort"]]
        for x in d["providers"]["local"]["models"].values():
            x["limit"]["output"] = out
        d["permissions"].append({"action": "question", "resource": "*", "effect": "deny"})   # 無人なので質問させない
        conf.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        self.exe, self.work, self.id, self.events = cmd[0], work, None, ""

    def say(self, text, seconds):
        cmd = [self.exe, "run", "--standalone", "--format", "json"] + (["--session", self.id] if self.id else []) + [text]
        p = subprocess.Popen(cmd, cwd=self.work, env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            out, done = p.communicate(timeout=max(5, seconds))[0], True
        except subprocess.TimeoutExpired:
            kill_tree(p.pid)
            out, done = p.communicate()[0], False
        out = out.decode("utf-8", "replace")
        self.events += out
        if s := re.search(r'"sessionID":\s*"(ses_[^"]+)"', out):
            self.id = self.id or s[1]
        if not self.id or (done and p.returncode):
            raise RuntimeError(f"OpenCode code {p.returncode}: {out[-400:]}")
        return done


def solve_files(cfg, m, t, work, guard):
    """ファイルを作る課題。不合格なら理由を見せて、最大 ATTEMPTS 回まで直させる。"""
    for n, s in t["files"].items():
        (work / n).write_text(s, encoding="utf-8", newline="\n")
    coder, t0, tries = Coder(cfg, m, work, guard), time.time(), []
    prompt = t["prompt"] + "\n\nファイルは今の作業フォルダにあります。人への質問はせず、ファイルの編集まで終えてください。"
    for _ in range(1 if t["kind"] == "review" else ATTEMPTS):
        done = coder.say(prompt, coder.cap - (time.time() - t0))
        if t["kind"] == "code":
            ok, note = run_test(t["lang"], work, t["test"])
        elif t["kind"] == "review":
            ok, note = grade_review(t, parse_json(read(work / "review.json")))
        else:
            text = read(work / "answer.txt")
            ok, note = grade_text(t, text) if text.strip() else (False, "answer.txt がない")
        tries.append({"ok": ok, "note": note[-1200:], "s": round(time.time() - t0, 1), "cut": not done})
        if ok or not done:
            break
        prompt = f"確認したところ、条件を満たしていませんでした。原因を調べて直してください。\n\n{note[-1200:]}"
    names = [*t.get("solution", {}), "review.json", "answer.txt", *t["files"]]
    return tries, {n: read(work / n)[:20000] for n in dict.fromkeys(names) if (work / n).is_file()}


def solve_ask(cfg, m, t):
    img = str(ROOT / "images" / "bench" / f"{t['id']}.png") if t["kind"] == "image" else None
    r = ask(cfg.base_url, t["prompt"], img, max_tokens=LIMITS[m.settings["reasoning_effort"]][1])
    ok, note = grade_image(t, parse_json(r["answer"]))
    return [{"ok": ok, "note": note, "s": round(r["total_s"], 1), "cut": r["finish_reason"] != "stop"}], {"answer": r["answer"], "tps": (r["timings"] or {}).get("predicted_per_second")}


def docker_ready():
    ok = lambda: subprocess.run(["docker", "info"], capture_output=True).returncode == 0
    if ok():
        return True
    start_docker()
    for _ in range(90):
        time.sleep(2)
        if ok():
            return True
    return False


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", default=result_name("work-bench"), help="results/ の下の名前。Mac の既定は work-bench-mac")
    p.add_argument("--rounds", type=int, default=2)
    p.add_argument("--effort", choices=list(LIMITS), help="考える深さ。省くと config.toml の [agents]")
    p.add_argument("--models", nargs="*", default=["unsloth-iq3m", "chips-iq3m"])
    p.add_argument("--only", nargs="*", help="課題の id")
    p.add_argument("--until", help="HH:MM を過ぎたら新しい課題を始めない(今日の時刻)")
    a = p.parse_args()
    out = ROOT / "results" / a.run
    out.mkdir(parents=True, exist_ok=True)
    log = out / "results.jsonl"
    old = [json.loads(l) for l in read(log).splitlines() if l.endswith("}")]
    if theirs := other_os(old):
        sys.exit(f"{out} には {theirs} で測った記録があります。混ざらないように、--run で別の名前にしてください")
    host = host_info()
    # 環境の失敗(error)は、次に動かしたときにやり直す
    done = {(r["model"], r["task"], r["round"]) for r in old if not r.get("error")}
    STOP.unlink(missing_ok=True)
    over = lambda: STOP.exists() or (a.until and datetime.now().strftime("%H:%M") >= a.until)
    tasks = [t for t in TASKS if not a.only or t["id"] in a.only]
    fails = 0
    for rnd in range(1, a.rounds + 1):
        for name in a.models:
            for image in (False, True):
                todo = [t for t in tasks if (t["kind"] == "image") == image and (name, t["id"], rnd) not in done]
                if not todo or over():
                    continue
                if any(t["kind"] == "code" for t in todo) and not docker_ready():
                    say("Docker が動かないので、コードの課題を飛ばします")
                    todo = [t for t in todo if t["kind"] != "code"]
                cfg = Config()
                m = cfg.model(name)
                conf = cfg.raw["agents"]
                m.settings.update(ctx=49152 if image else conf["ctx"], mmproj_gpu=False, reasoning_effort=a.effort or conf["reasoning_effort"])
                if not image:
                    m.mmproj = None
                try:
                    with running(cfg, m), NetGuard(out / "blocked.jsonl") as guard:
                        for t in todo:
                            if over():
                                break
                            rec = {"model": name, "task": t["id"], "cat": t["cat"], "level": t["level"], "round": rnd, "effort": m.settings["reasoning_effort"],
                                   "time": datetime.now().isoformat(timespec="seconds"), "host": host, "llama": cfg.llama["version"]}
                            t0 = time.time()
                            try:
                                if t["kind"] in ("image", "ask"):
                                    rec["tries"], rec["output"] = solve_ask(cfg, m, t)
                                else:
                                    work = Path(conf["home_dir"]).parent / "bench" / a.run / f"{name}-{t['id']}-{rnd}-{int(t0)}"
                                    work.mkdir(parents=True)
                                    rec["tries"], rec["output"] = solve_files(cfg, m, t, work, guard)
                                fails = 0
                            except Exception as e:   # 1つの失敗で全体を止めない
                                rec["error"] = hide_home(f"{type(e).__name__}: {e}")[:800]
                                fails += 1
                            rec["seconds"] = round(time.time() - t0, 1)
                            with log.open("a", encoding="utf-8") as f:
                                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                            last = rec.get("tries", [{}])[-1]
                            say(f"{rnd}周目 {name} {t['id']}: " + ("環境の失敗 " + rec["error"][:150] if "error" in rec else
                                f"{'合格' if last['ok'] else '不合格'}({len(rec['tries'])}回目) {rec['seconds']:.0f}秒"))
                            build(out)
                            if fails >= 3:
                                raise RuntimeError("続けて3回失敗したので、サーバーを起動し直します")
                except (Exception, SystemExit) as e:
                    say(f"{name} を中断: {type(e).__name__}: {e}")
                    fails = 0
                    time.sleep(20)
    build(out)
    say(f"終了。まとめ: {out / 'summary.html'}")


if __name__ == "__main__":
    main()
