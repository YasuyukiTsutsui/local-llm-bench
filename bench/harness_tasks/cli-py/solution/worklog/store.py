import json
import os
import tempfile
from datetime import date

from .errors import WorklogError


def _valid(e):
    return (isinstance(e, dict) and type(e.get("id")) is int and isinstance(e.get("project"), str)
            and type(e.get("minutes")) is int and isinstance(e.get("date"), str))


def load(path):
    if not path.exists():
        return {"entries": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        raise WorklogError(f"cannot read {path}: {e}") from None
    if not (isinstance(data, dict) and isinstance(data.get("entries"), list) and all(map(_valid, data["entries"]))):
        raise WorklogError(f"broken data file: {path}")
    return data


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
    text = json.dumps(data, ensure_ascii=False, indent=2)
    fd, temp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
