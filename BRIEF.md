# BRIEF: local-llm-bench

作成: 2026-12-22(project-hub での相談から)

## やりたいこと

このPCで、ローカル LLM の Muse Glimmer 1.5(Meta、30B、2026-12-18 公開、Apache 2.0)を画像入力つきで動かしたい。
**まず動かせるようにすることが最優先。** そのうえで、実行速度と精度がどのくらいかを確かめる。

(ユーザーの発言は「ニューズグリマー 1.5」。音声入力の表記ゆれと判断し、Muse Glimmer 1.5 として提示して進めた)

## できあがり(完成の基準)

1. 文章の質問と、画像を付けた質問の両方に、このPC上で答えが返る。
2. 速度の実測値がある: 最初の応答までの時間、生成 token/s、画像1枚の処理時間、VRAM 使用量。
3. 精度の結果がある: 用意した問題の正答率と、画像の読み取り(文字、写真の説明など)。

## 決まったこと

- 実行ツールは llama.cpp の `llama-server`。言語は Python。
- まず Unsloth 版の UD-IQ3_M、画像処理は CPU、コンテキスト 8K で動かす。
- 動いたあとで UD-IQ2_M / UD-IQ3_M / UD-Q4_K_XL を比べる。
- DFlash-2(高速化用の追加モデル)は後回し。まず無しで測る。
- Claude Code との接続は今回の対象外。
- GitHub の公開リポジトリで管理する(2026-12-26 に変更。当初は「載せない」)。公開しないものは `.gitignore` に書く。
- llama.cpp とモデルは `F:\llm` に置く(2026-12-22 決定)。
- CHiPS-Abliterated 版(https://huggingface.co/Kujirachan/Muse-Glimmer-1.5-30B-CHiPS-Abliterated-GGUF )も使う。
  モデルは今後も変わりうるので、`config.toml` で切り替える。

## まだ決まっていないこと

- 比較対象に、Ollama に取得済みの `gemma4:26b` と `gpt-oss:20b`(文章のみ)を加えるか
- 精度確認に使う問題と画像の中身

## PC の環境(2026-12-22 に確認)

- GPU: RTX 5070 Ti、VRAM 16,303MiB。普段のアプリだけで 1,721MiB 使用中だった。
  空きは 14,582MiB で、ファイルサイズと同じ単位(10進の GB)では約 15.3GB
- CPU: Core Ultra 7 265KF(20コア) / メモリ 32GB / Windows 11
- CUDA Toolkit v13.3、Python 3.12、uv、Ollama 0.40.23 が導入済み

## モデルのファイル

配布元: https://huggingface.co/unsloth/Muse-Glimmer-1.5-30B-GGUF

| ファイル | サイズ | 見込み(未実測) |
|---|---|---|
| `Muse-Glimmer-1.5-30B-UD-IQ2_M.gguf` | 12.25GB | ほぼ全部 GPU に載る。精度低下が心配 |
| `Muse-Glimmer-1.5-30B-UD-IQ3_M.gguf` | 13.35GB | 最初に試す |
| `Muse-Glimmer-1.5-30B-UD-Q4_K_XL.gguf` | 15.69GB | VRAM に収まらず、一部をメモリに逃がすので遅くなる |
| `mmproj-Muse-Glimmer-1.5-30B-Q4_K_M.gguf` | 1.66GB | 画像入力に必須(Q8_0 は 2.06GB、BF16 は 3.85GB) |
| `dflash-Muse-Glimmer-1.5-30B-Q4_K_M.gguf` | 1.88GB | 後回し |

## 参考記事の内容と確認結果

ユーザーから共有された記事(24GB GPU が前提)の要点。

確認できたこと:

- 1.5 の画像・動画対応は llama.cpp b13489(2026-12-19)で入った。https://github.com/ggml-org/llama.cpp/pull/35153
- モデルカードの推奨は temperature 1.0、top_p 0.95、top_k 64。思考の強さ `reasoning_effort` は low / medium / high / xhigh で、既定は最も重い xhigh。
- DFlash-2 には、Windows + CUDA でサーバーが落ちるという未解決の報告がある。https://github.com/ggml-org/llama.cpp/issues/35402
- 4bit の混合 KV 用オプション(PR 35154)はまだ取り込まれていない。

記事にあるが未検証のこと:

- `--no-mmproj-offload` で画像処理を CPU に移せる
- `-ctk q8_0 -ctv q8_0` で KV キャッシュを圧縮できる
- 温度 0 では思考が無限ループすることがある
- 思考はオフにできない(`-rea off` が効かないという報告は #35211)
- Ollama は VRAM 24GB 未満だとコンテキストを 4K に切り詰める
- DFlash-2 は `-md` と `--spec-type draft-dflash2` で有効にし、最大 2.2 倍速
  (Meta の案内では `--spec-type draft-dflash`。llama.cpp には両方の種類がある。どちらが正しいかは試すときに確認)

## muse-inference(Meta 公式エンジン)を使わない理由

ユーザーから参考として共有された https://github.com/meta-models/muse-inference を 2026-12-22 に確認した。
次の理由で、このPCでは llama.cpp を使う。

- 対応は macOS と Linux だけで、Windows 版はない。このPCの WSL2 には docker-desktop しかなく、
  `~/.wslconfig` で WSL2 のメモリが 14GB に制限されている(weight-space-programming 用の設定なので変えない)。
- 画像対応の CUDA 版モデルは、小さい方の INT4 でも 17.78GB あり、VRAM の総量(約 17.1GB)を超える。
  文章だけの版も 16.13GB で、空き(約 15.3GB)を超える。
- 一部をメモリに逃がす機能は、まだ要望の段階(Issue #119)。空き VRAM に合うモデルを選ぶ機能も要望の段階(Issue #13)。

参考にできる点:

- 簡単な質問は `reasoning_effort: "low"` で送る(README の例)。既定の xhigh より軽い。
- README の例は OpenAI 互換の `/v1/chat/completions`。計測スクリプトも同じ形式にすれば、あとでエンジンを替えやすい。

## Meta の llama.cpp 向け案内

https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B/blob/main/GETTING_STARTED.md

- 起動例のオプション: `-m` `--mmproj` `--image-max-tokens 4096` `-ngl 999` `-fa on`(ほかに DFlash-2 用のもの)。
  全部 GPU に載せる前提の例なので、VRAM 16GB に合わせて調整する。
- 各エンジンへの対応が取り込まれるまでは、最適な速度は期待しないようにと書かれている。

## 関連する既存プロジェクト・参考

- `~\git\computer-use-in-CilysSkylines1\docs\jev-omni.md`: llama.cpp の導入記録。
  そこで入れた `~\tools\llama.cpp\b11588\` は 1.5 の画像対応より古いので使えない。
  そのプロジェクトが使っているので、上書きせず別の場所に新しい版を入れる。
- https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B-GGUF (公式。使い方の案内へのリンクあり)
- https://unsloth.ai/docs/models/muse-glimmer (Unsloth のガイド)

## 最初の一歩

1. llama.cpp の b13489 以降の Windows CUDA 版を入手し、既存の b11588 とは別の場所に置く。
2. UD-IQ3_M と mmproj を取得し、画像処理 CPU・コンテキスト 8K で `llama-server` を起動する。VRAM が足りなければ UD-IQ2_M に替える。
3. 文章1問と画像1枚で答えが返ることを確かめ、token/s と VRAM 使用量を記録する。
