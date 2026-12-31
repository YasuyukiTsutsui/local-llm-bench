"""config.toml を読み、選んだモデルの設定を返す。"""
import argparse
import os
import sys

# macOS に付属の Python は古いので、分かる文で止める(Path.is_junction などが要る)
if sys.platform == "darwin" and sys.version_info < (3, 12):
    sys.exit("Python 3.12 以上で実行してください(docs/mac-setup.md)")

import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

for _s in (sys.stdout, sys.stderr):
    _s.reconfigure(encoding="utf-8", errors="replace")

MODEL_KEYS = {"repo", "file", "mmproj", "mmproj_repo"}


def expand(v):
    """「~/」で始まる値を、ホームフォルダに置き換える(設定ファイルにユーザー名を書かずに済むように)。"""
    if isinstance(v, str):
        return os.path.expanduser(v) if v.startswith("~/") else v
    if isinstance(v, dict):
        return {k: expand(x) for k, x in v.items()}
    return [expand(x) for x in v] if isinstance(v, list) else v


@dataclass
class Model:
    name: str
    settings: dict       # defaults にモデル個別の値を重ねたもの
    files: list          # [(repo, file, ローカルのパス)]
    path: Path
    mmproj: Path | None


class Config:
    def __init__(self, path=ROOT / "config.toml"):
        self.raw = expand(tomllib.loads(Path(path).read_text(encoding="utf-8")))
        self.server = self.raw["server"]
        self.llama = self.raw["llama"]
        self.llama_dir = Path(self.raw["paths"]["llama_dir"]) / self.llama["version"]
        self.models_dir = Path(self.raw["paths"]["models_dir"])
        self.base_url = f"http://{self.server['host']}:{self.server['port']}"

    def model(self, name=None) -> Model:
        name = name or self.raw["active"]
        models = self.raw["models"]
        if name not in models:
            sys.exit(f"モデル '{name}' は config.toml にありません。候補: {', '.join(models)}")
        own = models[name]
        defaults = self.raw["defaults"]
        # 書き間違えた項目が黙って無視されるのを防ぐ
        unknown = set(own) - set(defaults) - MODEL_KEYS
        missing = {"repo", "file"} - set(own)
        if unknown or missing:
            sys.exit(f"[models.{name}] の誤り: 不明な項目 {sorted(unknown)} / 不足 {sorted(missing)}")
        files = [(own["repo"], own["file"])]
        if own.get("mmproj"):
            files.append((own.get("mmproj_repo", own["repo"]), own["mmproj"]))
        files = [(r, f, self.models_dir / r / f) for r, f in files]
        return Model(name, {**defaults, **own}, files, files[0][2],
                     files[1][2] if len(files) > 1 else None)


def parser(doc):
    p = argparse.ArgumentParser(description=doc)
    p.add_argument("--model", help="config.toml の active の代わりに使うモデル名")
    return p
