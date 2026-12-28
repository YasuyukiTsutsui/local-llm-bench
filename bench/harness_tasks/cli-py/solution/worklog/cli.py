import argparse
import json
import sys
from datetime import date

from . import config, formatting, store
from .errors import WorklogError


def _day(text):
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        try:
            date.fromisoformat(text)
            return text
        except ValueError:
            pass
    raise argparse.ArgumentTypeError(f"invalid date: {text}")


def _project(text):
    if not text.strip():
        raise argparse.ArgumentTypeError("project is empty")
    return text.strip()


def _minutes(text):
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("minutes must be positive")
    return value


def _round(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("round must be 0 or more")
    return value


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(f"error: {message}", file=sys.stderr)
        raise SystemExit(2)


def build_parser():
    parser = Parser(prog="worklog")
    parser.add_argument("--file", help="記録ファイル")
    parser.add_argument("--config", help="ユーザー設定ファイル")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="作業を記録する")
    add.add_argument("project", type=_project)
    add.add_argument("minutes", type=_minutes)
    add.add_argument("--date", type=_day)
    add.add_argument("--note", default="")

    ls = sub.add_parser("list", help="記録を一覧する")
    ls.add_argument("--project")

    edit = sub.add_parser("edit")
    edit.add_argument("id", type=int)
    edit.add_argument("--project", type=_project)
    edit.add_argument("--minutes", type=_minutes)
    edit.add_argument("--date", type=_day)
    edit.add_argument("--note")

    report = sub.add_parser("report")
    report.add_argument("--from", dest="start", type=_day)
    report.add_argument("--to", dest="end", type=_day)
    report.add_argument("--by", choices=["project", "day"], default="project")
    report.add_argument("--round", type=_round)
    report.add_argument("--format", choices=["text", "json"])
    return parser


def report(data, args, settings):
    step = settings["round"]
    groups = {}
    for e in data["entries"]:
        if (args.start and e["date"] < args.start) or (args.end and e["date"] > args.end):
            continue
        minutes = e["minutes"]
        if step:
            minutes = -(-minutes // step) * step
        key = e["project"] if args.by == "project" else e["date"]
        groups[key] = groups.get(key, 0) + minutes
    rows = sorted(groups.items(), key=(lambda x: (-x[1], x[0])) if args.by == "project" else (lambda x: x[0]))
    total = sum(groups.values())
    if settings["format"] == "json":
        return json.dumps({"groups": [{"key": k, "minutes": m} for k, m in rows], "total": total}, ensure_ascii=False)
    return formatting.table(rows + [("TOTAL", total)])


def run(args):
    if args.command == "edit" and all(v is None for v in (args.project, args.minutes, args.date, args.note)):
        raise WorklogError("nothing to change", 2)
    if args.command == "report" and args.start and args.end and args.start > args.end:
        raise WorklogError("--from is after --to", 2)
    settings = config.resolve(args)
    path = settings["file"]
    data = store.load(path)
    if args.command == "add":
        entry = store.add(data, args.project, args.minutes, args.date, args.note)
        store.save(path, data)
        print(f"added {entry['id']}")
    elif args.command == "list":
        for entry in data["entries"]:
            if args.project is None or entry["project"] == args.project:
                print(formatting.entry_line(entry))
    elif args.command == "edit":
        entry = next((e for e in data["entries"] if e["id"] == args.id), None)
        if entry is None:
            raise WorklogError(f"no entry: {args.id}", 1)
        for key in ("project", "minutes", "date", "note"):
            if getattr(args, key) is not None:
                entry[key] = getattr(args, key)
        store.save(path, data)
        print(f"updated {args.id}")
    else:
        print(report(data, args, settings))


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        run(args)
    except WorklogError as e:
        print(f"error: {e}", file=sys.stderr)
        return e.code
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 3
    return 0
