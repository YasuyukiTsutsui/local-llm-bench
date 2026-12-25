"""調査メモがそろったあとに落ちた調査の続き。新しい会話で、レポート作成だけを行う。
python scripts/research_resume.py --model chips-iq3m --run x-trends-20261222"""
import json
import re
import time
from datetime import datetime
from pathlib import Path

from config import ROOT, Config, parser
from research import FIX, REPORT, Session, problem
from serve import running

p = parser(__doc__)
p.add_argument("--run", required=True)
a = p.parse_args()
cfg = Config()
conf = cfg.raw["research"]
m = cfg.model(a.model)
m.settings.update(ctx=conf["ctx"], reasoning_effort=conf["reasoning_effort"])
m.mmproj = None
work = Path(conf["work_dir"]) / a.run / m.name
notes, report = work / "notes.md", work / "report.html"
ev = [json.loads(l) for l in (work / "events.jsonl").open(encoding="utf-8") if l.startswith("{")]
words = list(dict.fromkeys(re.findall(r"(?m)^\d+\. (.+)$", (work / "trends.txt").read_text(encoding="utf-8"))))
with running(cfg, m):
    t1 = time.perf_counter()
    s = Session(conf["opencode"], work, m.name)
    s.say(REPORT, 1500)
    for _ in range(2):
        if not (why := problem(report)):
            break
        s.say(FIX.format(why=why), 900)
    t2 = time.perf_counter()
text = "\n".join(l for l in notes.read_text(encoding="utf-8").splitlines() if sum(w in l for w in words) < 25)
log = (work / "events.jsonl").read_text(encoding="utf-8", errors="replace")
info = {"model": m.name, "run": a.run, "settings": m.settings, "stop": "調べ直しの途中で OpenCode の要約が失敗。レポートは新しい会話で作成",
        "session": s.id, "research_min": round((ev[-1]["timestamp"] - ev[0]["timestamp"]) / 60000, 1), "report_min": round((t2 - t1) / 60, 1),
        "words": len(words), "not_noted": [w for w in words if w not in text], "report_problem": problem(report),
        "websearch": len(re.findall(r'"tool":\s*"websearch"', log)), "webfetch": len(re.findall(r'"tool":\s*"webfetch"', log))}
out = ROOT / "results" / a.run
for src, dst in ((report, f"{m.name}.html"), (notes, f"{m.name}-notes.md")):
    if src.exists():
        (out / dst).write_bytes(src.read_bytes())
(out / f"{m.name}.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
print(datetime.now(), json.dumps({k: v for k, v in info.items() if k != "settings"}, ensure_ascii=False))
