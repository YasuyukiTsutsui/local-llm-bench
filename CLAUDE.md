# local-llm-bench

このPCで Muse Glimmer 1.5 を画像入力つきで動かし、実行速度と精度を確かめる。

## 最初にやること

`BRIEF.md` を読む。project-hub での相談の経緯、決定事項、未決事項がまとまっている。
「まだ決まっていないこと」は、作業に入る前に必要な分だけユーザーに確認する。

## 構成

| パス | 役割 |
|------|------|
| `config.toml` | モデルの一覧と切り替え(`active`)、置き場所、起動条件 |
| `scripts/` | 起動と計測のスクリプト |
| `prompts/` | 精度確認用の問題(日本語、推論、コードなど) |
| `images/` | 画像入力のテスト用 |
| `bench/` | 普段の作業を模した25課題の検証と、無人実行(`away.py`) |
| `docs/` | 調べたことのまとめ |
| `results/` | 計測結果とまとめ |

## 方針

- 言語・ツール: Python、llama.cpp の `llama-server`(b13489 以降)
- 最優先は、文章と画像の両方で動く状態にすること。比較や高速化はそのあと。
- モデル本体(`*.gguf`)は git に入れない。
- 温度は 0 にしない(temp 1.0 / top-k 64)。答えが毎回変わるので、精度は同じ問題を複数回解かせて測る。
- 速度や VRAM は実測値を書く。未検証の情報はそう明記する。

## コマンド

Python は標準ライブラリだけを使う(ダウンロードには `hf` コマンドも必要)。どれも `--model <名前>` で一時的にモデルを変えられる。

```
python scripts/install_llama.py   # llama.cpp を取得(config.toml の [llama] の版)
python scripts/download.py        # モデルと mmproj を取得し、SHA-256 を照合
python scripts/progress.py        # ダウンロードの進み具合(別の窓で。モデル名は --model なしで並べる)
python scripts/serve.py           # サーバー起動。http://127.0.0.1:8091 でチャットもできる
python scripts/check.py           # 文章1問+画像1枚の動作確認と計測。サーバーは自動で起動・停止する
```

ハーネス(OpenCode / Pi / Goose)は `python scripts/agent.py <名前>` で起動する。使い方と安全対策は `docs/harness-usage.md`。
直接 exe を起動すると対策が効かない。版を上げたら `scripts/netcheck.py` を通す。

作業検証は `python bench/run.py`、無人で全部動かすのは `python bench/away.py`(どちらも続きから再開する)。
進み具合は `results/away/progress.log`、まとめは `results/work-bench/summary.html`。止めるには `bench/STOP` を作る。
課題や採点を変えたら `python bench/selfcheck_code.py` と `python bench/selfcheck_run.py` を通す。
採点の誤りを直した3課題は `results/work-bench-v2` で測り直した。正しいまとめは `results/effort.html`。
ローカルに仕事を渡すのは `python scripts/delegate.py code "<指示>" --dir D --test "<コマンド>"`、「Claude だけ」との比較は `python bench/hybrid.py`。
株価予測は `python stock/predict.py`(記録)と `python stock/score.py`(採点)。
結果の図入りまとめは `results/stock-report-20261222/index.html`(作り直しは `python stock/report_data.py`)、予測の成績は `docs/stock-backtest.md`。
過去の検証は `python stock/collect.py`(集める)→ `python stock/backtest.py run`(予測)→ `report`。見出しの単語の分析は `docs/word-analysis.md`。
Claude Code との連携の計画と実測は `docs/claude-local-plan.md`、株価予測エージェントの計画は `docs/stock-agent-plan.md`。

Claude Terminal のローカル LLM モード(音声入力つき)は `local_mode/`。使い方と変え方は `docs/local-mode.md`。
速いタブ(Basalt、画像なし)は `[local_mode.basalt]`。GPU には片方だけ載り、送信すると載せ替わる。検証結果は `docs/basalt-result.md`、測り直しは `python bench/basalt.py`。
タブはコンテナの中で確認なしで動く(`local_mode/sandbox.py`)。`sandbox.py` か `local_mode/sandbox/` を変えたら `python local_mode/sandbox.py check` を通す。

ハーネス(設定、手順書、頼み方)の新しい工夫は、`docs/harness-compare.md` の手順で 2026-12-28 の基準と比べる。`bench/harness_tasks/` の今ある課題は変えない。

中のブラウザ操作(Playwright CLI)の仕様と成績は `docs/browser-plan.md`、測り直しは `python bench/browser_tasks.py`(続きから再開)。

計測は1モデルずつ行う。ダウンロードや別のモデルと同時に動かすと数字がぶれる。
