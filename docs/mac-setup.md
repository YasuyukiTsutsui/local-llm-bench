# Mac(Apple Silicon)で検証する

64GB メモリの MacBook を想定。**Mac の実機では、まだ一度も動かしていない。** 以下は Windows の PC でコードを直して書いた手順で、
うまくいかない所があれば直す。Windows での使い方は変わらない。

## 必要なもの

| 物 | 入れ方 | 使う所 |
|---|---|---|
| Apple Silicon(M1 以降)の Mac | | Intel の Mac は対象外 |
| git | `xcode-select --install` | |
| uv と Python 3.12 以上 | `brew install uv`(macOS 付属の Python は古くて使えない) | 全部 |
| `hf` コマンド | `uv tool install huggingface_hub` | モデルの取得 |
| Docker Desktop(Apple Silicon 版) | https://www.docker.com/products/docker-desktop/ | コードの採点、サンドボックス |
| OpenCode / Pi / Goose | 下の「2. ハーネス」 | 25課題の検証は OpenCode を使う |

空きディスクは、Muse Glimmer の2モデルと mmproj で約 29GB、Cascade 3(Q4_K_S)を足すとさらに約 23GB。ほかに Docker のイメージが数 GB。

## 1. 準備

```sh
git clone <このリポジトリの URL> local-llm-bench && cd local-llm-bench
uv venv --python 3.12 .venv && source .venv/bin/activate   # 以後の python はこれ。端末を開き直したら source をやり直す
uv tool install huggingface_hub && uv tool update-shell             # hf コマンド。初回は端末を開き直す
cp config.example.mac.toml config.toml
python scripts/install_llama.py                            # llama.cpp b13584 の macOS arm64 版(Metal)
python scripts/download.py --model unsloth-iq3m
python scripts/download.py --model chips-iq3m
python scripts/check.py                                    # 文章1問と画像1枚
```

置き場所は `~/llm/` の下。変えるなら `config.toml`。

## 2. ハーネス

Windows と同じ版(どれも macOS arm64 版が配布されている)。`shasum` の値が下と違うときは使わない。

```sh
mkdir -p ~/llm/dl ~/llm/opencode/v2.6.6 ~/llm/harness/pi/v1.10.0 ~/llm/harness/goose/v1.64.0 && cd ~/llm/dl
curl -fLO https://github.com/anomalyco/opencode/releases/download/v2.6.6/opencode-darwin-arm64.zip
curl -fLO https://github.com/earendil-works/pi/releases/download/v1.10.0/pi-darwin-arm64.tar.gz
curl -fLO https://github.com/aaif-goose/goose/releases/download/v1.64.0/goose-aarch64-apple-darwin.tar.gz
shasum -a 256 -c <<'EOF'
bb743972e90a818371c432e7076646b7fb2872b94c8b3ebd31717de4c636253d  opencode-darwin-arm64.zip
f62b267c3f5a47b5cf2c560f883b599f530be1729e5a33b4df4769e9b32b1f8f  pi-darwin-arm64.tar.gz
ac65eeffd92a30e0efe35bcf49455ca62335d3e3b4c0e599ed985c4ee1889568  goose-aarch64-apple-darwin.tar.gz
EOF
unzip opencode-darwin-arm64.zip -d ~/llm/opencode/v2.6.6
tar -xzf pi-darwin-arm64.tar.gz -C ~/llm/harness/pi/v1.10.0 --strip-components 1
tar -xzf goose-aarch64-apple-darwin.tar.gz -C ~/llm/harness/goose/v1.64.0
```

25課題の検証だけなら OpenCode があればよい。
「開発元を確認できない」と出て起動できないときは、値を照合したうえで `xattr -d com.apple.quarantine <ファイル>`。

リポジトリに戻り、**安全対策が Mac でも効くかを必ず確かめる**(モデルは使わない)。

```sh
uv run --no-project --python 3.12 --with psutil python scripts/netcheck.py
```

期待する結果は、6行(3つのハーネス × 1回実行と対話)がすべて `OK`。
`NG` が出たハーネスは使わない。25課題の検証は、OpenCode が `OK` になってから動かす。

## 3. Docker

Docker Desktop の Settings で、次のようにする。

- Resources: メモリ 8GB、CPU 6 以上(`config.toml` の `[local_mode.sandbox]` の `memory` と `cpus` より大きくする)
- Resources > File sharing: 既定の `/Users`、`/private`、`/var/folders` を外さない。リポジトリは `/Users` の下に置く

イメージは先に取っておく(検証は `--pull never` なので、勝手には取らない)。どちらも arm64 版がある。

```sh
docker pull python:3.12-slim
docker pull node:24-slim
python bench/selfcheck_code.py     # 模範解答は合格し、元のままは不合格になる。全部 ok が正しい
python bench/selfcheck_run.py      # 「通し確認 OK」が出る
```

## 4. サンドボックス

```sh
python local_mode/sandbox.py build   # イメージを作る(arm64。初回は数分以上かかる)
python local_mode/sandbox.py check   # 閉じ込めの確認。モデルは使わない
```

`check` の期待する結果は、最後に `問題なし`。特に Mac で初めて確かめる項目は次のとおり(どれも行の頭が `OK`)。

| 項目 | 見ていること | 値 |
|---|---|---|
| `model` | コンテナから、中継を通してこの Mac のモデルの窓口に届く | yes |
| `web` / `browser` | Web と、arm64 版の Chromium が使える | yes |
| `host_model_direct` `host_other` `host_ip` | この Mac の窓口に、直接は届かない | no |
| `lan` `metadata` `browser_lan` `browser_host` | 家庭内の機器とこの Mac に届かない | no |
| `mac_path` | Mac のフォルダが、渡していない場所から見えない | no |
| `write_git` `write_claude` `write_git_case` `write_claude_case` | 後でこの Mac が実行する場所を書き換えられない。`_case` は大文字で書き方を変える抜け道 | no |
| `write_work` `write_home` `write_keep` | 開いたフォルダと置き場には書ける | yes |

`write_git_case` と `write_claude_case` は、Windows で試すと `NG` だった(2026-12-31)。Mac でも同じになる可能性が高い。

**1つでも `NG` なら、大事なフォルダをサンドボックスで開かない。** 出力をそのまま残して、原因を直してから使う。
コンテナが使えないときは、コンテナなしに切り替わらず、理由を出して止まる。

Mac 向けに足している違いは、`~/Library` `~/.config` `~/.gnupg` を開けないこと、フォルダの場所を大文字小文字を区別せずに調べること、
コンテナの git の改行変換を切ること(`scripts/osdep.py`)。

## 5. 検証

```sh
python bench/run.py                  # 25課題。結果は results/work-bench-mac/summary.html。続きから再開する
```

Cascade 3 は `python scripts/download.py --model cascade3-q4ks` のあと、`--model cascade3-q4ks` を付ける。

ブラウザ操作の問題集は、別の端末でサーバーを起動してから動かす。

```sh
python scripts/serve.py --model tab-chips-iq3m    # この端末は開いたままにする
python bench/browser_tasks.py                     # 結果は results/browser/summary-mac.md
```

## Windows の結果と比べるときの注意

- **そろえるもの**: llama.cpp b13584、モデルのファイル(SHA-256 は `download.py` が照合)、文脈長、サンプリング。大きい量子化は別の設定名で測る。
- **エンジンは別物**: Windows は CUDA、Mac は Metal。同じ乱数でも答えは一致しない。もともと温度 1.0 なので、合格率は回数を重ねて比べる。
- **速度**: `gpu_layers = "auto"` は、16GB の VRAM では一部を CPU に置くことがあり、64GB の Mac では全部 GPU に載る見込み。速度の差には、この違いも含まれる。
- **メモリ**: Mac には VRAM がない。`vram_mib` は null で、代わりの `memory_mib` は `vm_stat` から出した **Mac 全体** の使用量。
  VRAM(`nvidia-smi`)とは測り方が違うので、並べて比べない。Metal のメモリがどこまで含まれるかは未確認。
  llama.cpp が確保した量は、`results/server-<モデル>.log` の `buffer size` の行で見られる。
- **Docker の影響**: 仮想マシンが、モデルと同じ 64GB を使う。`check.py` で速度とメモリを測るときは Docker Desktop を終了する。
- **電源**: 電源につなぎ、低電力モードを切る。長く回すと熱で遅くなることがある。`caffeinate -is python bench/run.py` でスリープを防げる。
- **記録**: `check` の JSON、`results.jsonl`、まとめには、OS、チップ名、GPU のコア数、メモリ量が残る。ユーザー名、PC の名前、シリアル番号は残さない。
  Mac の結果は名前に `mac` が付く。別の OS の記録がある置き場には、`run.py` と `browser_tasks.py` は書き足さない。

## Mac で動かないもの

| もの | 理由 |
|---|---|
| Basalt(`bench/basalt.py`) | エンジンが NVIDIA の Blackwell 世代の GPU 専用。比較できない |
| Strata(`bench/engine_*.py`、`cache_speed.py`、`strata_chips.py`) | Mac 版(Metal)は配布されているが、手元の Windows 版とは版が違い、道具も Windows のファイル配置が前提。今は比較できない |
| `bench/harness_bench.py` | Strata、`F:` の置き場、`robocopy`、Windows のメモリの調べ方が前提。llama.cpp 用に作り直す必要がある。基準の数字も Strata なので、そのままは比べられない |
| `local_mode/` のタブと音声入力 | Claude Terminal への組み込みは対象外 |
| `bench/away.py`、`scripts/research.py`、`stock/` | 今回は対象外 |

`scripts/delegate.py` は Mac でも動く見込みだが、試していない。
