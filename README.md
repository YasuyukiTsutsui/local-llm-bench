# local-llm-bench

このPC(RTX 5070 Ti / VRAM 16GB)で、ローカル LLM の Muse Glimmer 1.5 を画像入力つきで動かす。
まず動く状態を作り、そのあと実行速度と精度を確かめる。

使い方は `CLAUDE.md` の「コマンド」を参照。モデルの切り替えは `config.toml` の `active` を書き換える。
最初の実測値は `results/first-run.md` にある。
Mac(Apple Silicon)で同じ検証をする手順は `docs/mac-setup.md`(実機では未確認)。

## 始め方

`config.example.toml` を `config.toml` という名前で写し、置き場所(`F:/llm` など)と `<ユーザー名>` を自分の環境に合わせる。

## 主な結果

- 設定で速くなるか: `docs/speed-settings.md`
- Strata と llama.cpp の比較: `docs/strata-vs-llama.md`
- 作業検証のまとめ: `results/effort.html`
- ブラウザ操作の成績: `docs/browser-plan.md`

どれも RTX 5070 Ti 16GB の1台で測った値。モデル本体、集めたニュースの見出しと株価は載せていない。
