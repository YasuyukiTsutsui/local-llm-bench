"""config.toml の [llama] で指定した llama.cpp(Windows CUDA 版)を取得して展開する。"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from config import Config


def main():
    cfg = Config()
    ver, cuda, dest = cfg.llama["version"], cfg.llama["cuda"], cfg.llama_dir
    if (dest / "llama-server.exe").exists():
        print(f"導入済み: {dest}")
        return
    if dest.exists():
        sys.exit(f"{dest} が途中の状態で残っています。中身を確認して消してから、やり直してください。")
    url = f"https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{ver}"
    with urllib.request.urlopen(url) as r:
        assets = {a["name"]: a for a in json.load(r)["assets"]}
    names = [f"llama-{ver}-bin-win-cuda-{cuda}-x64.zip", f"cudart-llama-bin-win-cuda-{cuda}-x64.zip"]
    for n in names:
        if n not in assets:
            sys.exit(f"{ver} に {n} がありません。cuda の版を確認してください。")
    dest.parent.mkdir(parents=True, exist_ok=True)
    # 全部そろってから最終の場所へ移す
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp) / "out"
        for n in names:
            z = Path(tmp) / n
            print(f"取得中: {n}", flush=True)
            subprocess.run(["curl", "-fL", "-sS", "--retry", "3", "-o", str(z),
                            assets[n]["browser_download_url"]], check=True)
            with z.open("rb") as f:
                got = "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()
            if got != assets[n]["digest"]:
                sys.exit(f"{n} のハッシュが一致しません: {got}")
            with zipfile.ZipFile(z) as zf:
                zf.extractall(out)
        exe = next(out.rglob("llama-server.exe"))
        if exe.parent != out:  # zip がフォルダ入りの場合は平らにそろえる
            for p in list(exe.parent.iterdir()):
                shutil.move(str(p), str(out / p.name))
        shutil.move(str(out), str(dest))
    print(f"完了: {dest}")


if __name__ == "__main__":
    main()
