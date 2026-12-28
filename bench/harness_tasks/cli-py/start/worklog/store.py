import json
from datetime import date


def load(path):
    if not path.exists():
        return {"entries": []}
    return json.loads(path.read_text(encoding="utf-8"))


def add(data, project, minutes, day, note):
    entry = {
        "id": max((e["id"] for e in data["entries"]), default=0) + 1,
        "project": project,
        "minutes": minutes,
        "date": day or date.today().isoformat(),
        "note": note,
    }
    data["entries"].append(entry)
    return entry


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
