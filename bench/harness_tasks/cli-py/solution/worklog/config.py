import json
import os
from pathlib import Path

from .errors import WorklogError


def _valid(key, value):
    if key == "file":
        return isinstance(value, str) and value != ""
    if key == "round":
        return type(value) is int and value >= 0
    return value in ("text", "json")


def _read(path, required):
    if not path.exists():
        if required:
            raise WorklogError(f"config not found: {path}")
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        raise WorklogError(f"broken config {path}: {e}") from None
    if not isinstance(data, dict):
        raise WorklogError(f"config is not an object: {path}")
    out = {}
    for key in ("file", "round", "format"):
        if key in data:
            if not _valid(key, data[key]):
                raise WorklogError(f"invalid {key} in {path}")
            out[key] = data[key]
    if "file" in out:
        out["file"] = str(path.parent / out["file"])
    return out


def _env():
    out = {}
    for key in ("file", "round", "format"):
        value = os.environ.get("WORKLOG_" + key.upper())
        if not value:
            continue
        if key == "round":
            value = int(value) if value.isascii() and value.isdigit() else -1
        if not _valid(key, value):
            raise WorklogError(f"invalid WORKLOG_{key.upper()}")
        out[key] = value
    return out


def resolve(args):
    explicit = args.config or os.environ.get("WORKLOG_CONFIG")
    user = _read(Path(explicit) if explicit else Path.home() / ".worklog.json", bool(explicit))
    project = _read(Path(".worklog.json"), False)
    flags = {k: getattr(args, k, None) for k in ("file", "round", "format")}
    settings = {"file": "worklog.json", "round": 0, "format": "text", **user, **project, **_env(),
                **{k: v for k, v in flags.items() if v is not None}}
    settings["file"] = Path(settings["file"])
    return settings
