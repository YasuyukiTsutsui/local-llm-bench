import argparse
import sys

from . import config, formatting, store


def build_parser():
    parser = argparse.ArgumentParser(prog="worklog")
    parser.add_argument("--file", help="記録ファイル")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="作業を記録する")
    add.add_argument("project")
    add.add_argument("minutes", type=int)
    add.add_argument("--date")
    add.add_argument("--note", default="")

    ls = sub.add_parser("list", help="記録を一覧する")
    ls.add_argument("--project")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    path = config.data_file(args.file)
    data = store.load(path)

    if args.command == "add":
        if args.minutes <= 0:
            print("error: minutes must be positive", file=sys.stderr)
            return 2
        entry = store.add(data, args.project, args.minutes, args.date, args.note)
        store.save(path, data)
        print(f"added {entry['id']}")
    elif args.command == "list":
        for entry in data["entries"]:
            if args.project is None or entry["project"] == args.project:
                print(formatting.entry_line(entry))
    return 0
