import json
import os
from pathlib import Path


def user_config():
    path = Path.home() / ".worklog.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def data_file(flag):
    return Path(flag or os.environ.get("WORKLOG_FILE") or user_config().get("file") or "worklog.json")
