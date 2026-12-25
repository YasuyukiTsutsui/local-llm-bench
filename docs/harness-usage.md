# ハーネスの使い方と安全対策

```
python scripts/agent.py opencode                     # 今のフォルダで OpenCode
python scripts/agent.py pi --model chips-iq3m        # モデルを指定して Pi
python scripts/agent.py goose --shell --dir D:\work  # フォルダを指定し、確認つきのコマンド実行を許可
python scripts/agent.py opencode --web               # ウェブ検索とページ閲覧を許可
python scripts/agent.py chat                         # ブラウザのチャット画面だけ
```

`--model` を省くと `config.toml` の `active` を使う。同時に動かせるモデルは1つ。

## できること

| | OpenCode | Pi | Goose |
|---|---|---|---|
| 作業フォルダ内の読み書き | できる | できる | 書き込みは1回ずつ確認。読み取りは `--shell` が必要 |
| 作業フォルダの外 | 禁止 | 禁止 | **フォルダの制限はない**。確認画面で防ぐ |
| ウェブ | `--web` のときだけ | 禁止 | 禁止 |
| コマンド実行 | `--shell` で1回ずつ確認 | 禁止 | `--shell` で1回ずつ確認 |

## 対策

1. 外部通信はすべて `scripts/netguard.py`(関所)に向け、既定で全部拒否する。試みは `F:/llm/harness/logs` に残る。
2. `--web` でも、開発元への自動接続、クラウド AI、家庭内の機器、このPC自身あては拒否する。
3. 利用状況の送信、更新確認、共有、クラウドのモデルは設定でも止める。
4. APIキーなどの環境変数と、普段のユーザーフォルダの設定は渡さない。
5. 作業フォルダ内にある OpenCode と Pi 用の設定や拡張は読み込まない(他人のプロジェクトに仕込まれた設定を動かさないため)。
6. `llama-server` はこのPCの中だけで待ち受け、よそのサイトからの呼び出しと自身の外部通信も止める。

## 検査

```
uv run --no-project --python 3.12 --with psutil --with pywinpty python scripts/netcheck.py
```

悪意のある指示を出すモデルを模擬し、外部送信、フォルダ外の読み書き、コマンド実行ができないことを確かめる。
版を上げたら必ず実行する。2026-12-22 は3つとも合格(OpenCode 2.6.6 / Pi 1.10.0 / Goose 1.64.0、`--shell` なし)。

対策なしの場合に自動で接続しようとした先: OpenCode は `opencode.ai` と `models.opencode.ai`、
Pi は `pi.dev` と `github.com`、Goose は `models.dev`。Goose は対策後も接続を試みるが、関所で止まる。

## 残るリスク

- **`--shell` で許可したコマンドは、関所を無視して通信できる。** 内容を読んでから許可する。意味の分からないものは拒否する。
- **`--web` では、開いたページの文章がモデルをだまし、作業フォルダの中身を URL に載せて送らせる可能性がある。**
  秘密の情報があるフォルダでは使わない。検索語は検索会社(確認時は tinyfish.ai)に渡る。
- 関所はプロキシ設定に従うプログラムにだけ効く。検査では、関所を通らない接続は見つからなかった。
  OS のレベルで強制するなら、管理者権限で Windows ファイアウォールの送信規則を足す(未設定)。
- `scripts/research.py` は別の設定で動き、まだ関所を通していない。
