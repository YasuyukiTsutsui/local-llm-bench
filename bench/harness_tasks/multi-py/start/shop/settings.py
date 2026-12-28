import json
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


@lru_cache(maxsize=None)
def settings():
    """data/settings.json の中身。1回だけ読む。"""
    return json.loads((DATA / "settings.json").read_text(encoding="utf-8"))


def max_discount():
    return settings()["max_discount"]
