"""予測の台帳。1行に1件を足すだけで、各行が前の行のハッシュを持つので、あとから書き換えると分かる。
(このPCの持ち主が全部作り直すことまでは防げない)"""
import hashlib
import json
from pathlib import Path

PATH = Path(__file__).resolve().parent / "data" / "predictions.jsonl"


def digest(rec):
    return hashlib.sha256(json.dumps({k: v for k, v in rec.items() if k != "hash"}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def load(path=PATH):
    rows, prev = [], ""
    if path.exists():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            r = json.loads(line)
            if r["prev"] != prev or digest(r) != r["hash"]:
                raise ValueError(f"台帳の {n} 行目が書き換えられています")
            prev = r["hash"]
            rows.append(r)
    return rows


def append(rec, path=PATH):
    rows = load(path)
    rec = {**rec, "prev": rows[-1]["hash"] if rows else ""}
    rec["hash"] = digest(rec)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec
