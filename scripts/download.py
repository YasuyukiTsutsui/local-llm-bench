"""モデルと mmproj を Hugging Face から取得し、SHA-256 を照合する。取得済みなら何もしない。"""
import hashlib
import json
import subprocess
import sys
import urllib.request

from config import Config, parser


def expected_sha(repo, file):
    url = f"https://huggingface.co/api/models/{repo}/tree/main?recursive=true"
    with urllib.request.urlopen(url) as r:
        for f in json.load(r):
            if f["path"] == file:
                return f["lfs"]["oid"]
    sys.exit(f"{repo} に {file} がありません。")


def main():
    args = parser(__doc__).parse_args()
    cfg = Config()
    for repo, file, path in cfg.model(args.model).files:
        if path.exists():
            print(f"取得済み: {path}")
            continue
        want = expected_sha(repo, file)
        # 照合が済むまでは別フォルダに置き、完成品と区別する
        staging = cfg.models_dir / ".incoming" / repo
        print(f"取得中: {repo}/{file}", flush=True)
        subprocess.run(["hf", "download", repo, file, "--local-dir", str(staging)], check=True)
        got_path = staging / file
        with got_path.open("rb") as f:
            got = hashlib.file_digest(f, "sha256").hexdigest()
        if got != want:
            sys.exit(f"SHA-256 が一致しません: {got_path}\n  期待 {want}\n  実際 {got}")
        path.parent.mkdir(parents=True, exist_ok=True)
        got_path.rename(path)
        print(f"照合OK: {path}", flush=True)


if __name__ == "__main__":
    main()
