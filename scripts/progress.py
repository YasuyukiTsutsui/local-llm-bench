"""ダウンロードの進み具合をバーで表示する。別の窓で動かす。Ctrl+C で閉じても取得は続く。"""
import argparse
import json
import os
import sys
import time
import urllib.request

from config import Config

WIDTH = 30


def remote_files(repo):
    url = f"https://huggingface.co/api/models/{repo}/tree/main?recursive=true"
    with urllib.request.urlopen(url) as r:
        return {f["path"]: f for f in json.load(r)}


def size_now(path):
    """書き込み中のファイルは一覧上のサイズが古いことがあるので、開いて末尾の位置を見る。"""
    try:
        with path.open("rb") as f:
            return f.seek(0, os.SEEK_END)
    except OSError:
        return 0


def state(cfg, repo, file, path, info):
    """(取得済みバイト数, 状態)"""
    if path.exists():
        return info["size"], "完了"
    staging = cfg.models_dir / ".incoming" / repo
    if (staging / file).exists():
        return info["size"], "照合中"
    # hf は <...>.<SHA-256>.incomplete という名前で書き込む
    cache = staging / ".cache" / "huggingface" / "download"
    parts = list(cache.rglob(f"*{info['lfs']['oid']}*.incomplete"))
    if parts:
        return max(map(size_now, parts)), "取得中"
    return 0, "待機"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("models", nargs="*", help="モデル名(省略時は、取得を始めたものすべて)")
    args = p.parse_args()
    cfg = Config()
    files = {}
    for name in args.models or cfg.raw["models"]:
        for repo, file, path in cfg.model(name).files:
            files[path] = (repo, file)
    remote = {repo: remote_files(repo) for repo in {r for r, _ in files.values()}}
    rows = [(r, f, path, remote[r][f]) for path, (r, f) in files.items()]
    if not args.models:
        rows = [x for x in rows if state(cfg, *x)[1] != "待機"]
    if not rows:
        sys.exit("取得を始めたファイルはありません。")

    live = sys.stdout.isatty()
    if live:
        os.system("")  # Windows の古いコンソールでもカーソル移動を効かせる
    history = []
    while True:
        states = [state(cfg, *x) for x in rows]
        done, total = sum(s[0] for s in states), sum(x[3]["size"] for x in rows)
        history = [*history, (time.monotonic(), done)][-20:]
        span = history[-1][0] - history[0][0]
        speed = max(0, history[-1][1] - history[0][1]) / span if span else 0
        lines = []
        for (_, file, _, info), (got, label) in zip(rows, states):
            ratio = got / info["size"]
            n = int(WIDTH * ratio)
            lines.append(f"{file}\n  [{'█' * n}{'░' * (WIDTH - n)}] {ratio:6.1%}  "
                         f"{got / 1e9:5.2f} / {info['size'] / 1e9:5.2f} GB  {label}")
        rest = f"残り約 {(total - done) / speed / 60:.0f} 分" if speed else "残り時間は計測中"
        finished = all(s[1] == "完了" for s in states)
        lines.append("すべて完了" if finished else f"合計 {done / total:.1%}  {speed / 1e6:.1f} MB/s  {rest}")
        text = "\n".join(lines)
        print("\n".join(l + "\x1b[K" for l in text.split("\n")) if live else text, flush=True)
        if finished or not live:
            return
        time.sleep(1)
        print(f"\x1b[{text.count(chr(10)) + 1}A", end="")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
