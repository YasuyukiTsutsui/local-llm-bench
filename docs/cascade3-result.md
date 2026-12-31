# Nemotron-Labs-Cascade-3-30B-A3B の検証結果(2026-12-31)

**結論: この PC の普段使いは Muse Glimmer のままにする。** Cascade 3 は動くが、考える量が多くて1問に3〜15分かかり、合格も少なかった。
各課題1回ずつの結果で、21課題のうち採点できたのは6問。ここで区切った。

## 条件

- モデル: `bartowski/Nemotron-Labs-Cascade-3-30B-A3B-GGUF` の Q4_K_S(22.4GB、SHA-256 照合済み)。NVIDIA 公式、ggml-org、unsloth、lmstudio-community には GGUF がなかった。
- llama.cpp b13584、RTX 5070 Ti 16GB、文脈長 65,536。文章専用で、画像は使えない。
- temp 1.0 / top-p 0.95 / top-k なし(配布元の推奨)。思考はオン。深さは選べない。

## 課題(OpenCode、1問の上限15分。解き直しを含む)

| 課題 | Cascade 3 | Muse Glimmer(unsloth-iq3m、過去の成績) |
|---|---|---|
| fix-pager | 合格、162秒 | 合格 |
| fix-nan | 合格、294秒 | 合格 |
| fix-poller | 合格、901秒(上限で打ち切り。コードはできていた) | 合格、65〜70秒 |
| fix-daily | 不合格、901秒(上限で打ち切り。関数の引数が足りずエラー) | 合格、65〜86秒 |
| add-jobs | 不合格(解き直しても)、901秒(上限で打ち切り。実行の順番が違う) | 最終的に合格、98〜341秒 |
| data-prices | 合格、803秒 | 合格、75〜77秒 |

- Muse Glimmer は25課題×2周で最終的に50/50、平均約55秒。
- fix-release はメモリ不足で中断したので数えていない。中断までに書いたコードを後から採点すると合格だったが、存在しないファイルを読む空回りが続いていた(道具の呼び出し199回のうち176回がエラー)。
- この検証ではコマンドを実行できない。テストを動かしながら直すモデルには不利な面がある。

## 番号拾い(330行の表から20問、各1回)

| モデル | 正解 | 1問のトークン数 |
|---|---|---|
| Cascade 3 | 17/20(空の答え1、4,096トークンで打ち切り1、取り違え1) | 102〜500 が中心 |
| Muse Glimmer | 20/20 | 36〜78 |

## 速度と VRAM(RAM に置く MoE の層を変えて比べた。各1回、mmap で測定)

| `--n-cpu-moe` | コード / 文章 / 長い入力(token/s) | VRAM 最大 |
|---|---|---|
| 21 | 67.1 / 80.9 / 78.1 | 15,637 MiB |
| 23(採用) | 68.9 / 76.4 / 74.2 | 15,015 MiB |
| 25 | 68.1 / 72.4 / 68.8 | 13,925 MiB |

約1万トークンの読み込みは 706 token/s(23 のとき)。

## 設定(`config.toml` は git に入らないので、ここに残す)

```toml
[models.cascade3-q4ks]
repo = "bartowski/Nemotron-Labs-Cascade-3-30B-A3B-GGUF"
file = "Nemotron-Labs-Cascade-3-30B-A3B-Q4_K_S.gguf"
gpu_layers = "all"
top_k = 0
extra_args = [
  "--n-cpu-moe", 23,
  "--override-kv", "tokenizer.ggml.add_bos_token=bool:false",   # この GGUF は余分な <s> を付ける
  "-ctk", "q8_0", "-ctv", "q8_0",
  "--load-mode", "none",
  "--cache-ram", 0, "--ctx-checkpoints", 8,
  "--reasoning-budget", 8192,
  "--reasoning-budget-message", "I have thought about this long enough. I will stop here and give my final answer now, using what I already have.",
]
```

`--load-mode none` は必須。既定(mmap)では、GPU に載せた分もファイル全体が RAM に残り、空きが 1.0GiB まで減って2回止まった。none なら 12.7GiB 残り、65.5 → 77.7 token/s と速くもなった(各1回)。

## Mac で測るとき

- 64GB の Mac では `--n-cpu-moe` は要らないはず。`--load-mode none` が要るかは未確認。
- `bench/cascade_speed.py` は `--n-cpu-moe` がないと止まるので、`--ncmoe` を省略できるように直す。VRAM の値も Mac では取れない(null)。`bench/cascade_lookup.py` はそのまま動く見込み。

測り直し: `python bench/cascade_speed.py --ncmoe 23`、`python bench/cascade_lookup.py`、`python bench/run.py --run work-bench-cascade3 --models cascade3-q4ks`。
記録は `results/cascade3/` と `results/work-bench-cascade3/`。
