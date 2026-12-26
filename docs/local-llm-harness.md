# ローカル LLM のハーネスと周辺技術(2026-12-22 調査)

**この調査の OpenCode・Pi・Goose は、Claude Terminal のローカルのタブの中では動かない**(別に起動する道具)。タブの質を上げる仕組みは `auto-harness.md`。

対象の環境: RTX 5070 Ti 16GB(Blackwell 世代)/ メモリ 32GB / Windows 11 / Muse Glimmer 1.5 30B。

- 「実測」と書いた値だけが、このPCで測ったもの。ほかは各出典の値で、機種も版も違う。
- 比較候補のハーネスは、このPCに入れて測ってはいない。

## 結論: 用途別のおすすめ

| 用途 | 第1候補 | 理由 | 控え |
|---|---|---|---|
| ネット調査、レポート作成 | **OpenCode** | 検索、ページ取得、会話の自動圧縮、ファイル作成、細かい権限が最初からある。導入済み | Local Deep Research(引用付きの文章でよい場合) |
| コードの修正、日常の作業 | **Pi** | 最初に送る指示が約1,900 token と最小級。llama.cpp に正式対応し、Windows + RTX の手順書もある | OpenCode |
| 自動実行、軽さを最優先 | **Pi** | 第三者の計測でメモリが最小(154 MiB) | jcode(Rust。ただし数値は自己申告) |
| 画面で使う、社外ツールとつなぐ | **Goose** | Rust 製。デスクトップ版とコマンド版があり、Windows 版も配布 | LM Studio Bionic |
| ただの会話、画像の質問 | **llama-server の内蔵画面** | 追加のソフトが要らない。MCP(外部ツール接続)にも対応 | Open WebUI |

迷ったら、調査は OpenCode、作業は Pi の2本でよい。

## Rust 製のハーネス

| 名前 | Windows | ローカルモデル | このPCでの見立て |
|---|---|---|---|
| **Goose** | あり | 対応 | Rust 製の中の第1候補。画面版とコマンド版がある。最初に送る指示の量は未確認 |
| **jcode** | あり | Ollama、LM Studio 経由の記載あり。llama-server は未確認 | 軽さ重視の候補。軽さの数値は主に自己申告 |
| **Codex CLI** | あり | 設定で接続先を変えられる | 起動は速いが、最初に送る指示が約14,800 token と大きい |
| llx | **なし** | llama-server に対応 | 最軽量級だが、このPCでは使えない |

- Rust 製の利点は、起動の速さと本体のメモリの少なさ。モデルの生成速度は変わらない。
- Pi は TypeScript 製だが、最初に送る指示が約1,900 token と小さく、VRAM 16GB ではこちらの利点のほうが効きやすい。
- OpenCode は、Rust 版の画面が開発中。まだ配布されておらず、本体は TypeScript のサーバーのまま。

## 速度とリソース

### このPCで本当に効くのは「最初に送る指示の量」

VRAM 16GB では、使えるコンテキストが限られる。ハーネスが毎回送る指示が大きいと、そのぶん調べた資料を置く場所が減る。
一方、ハーネス本体のメモリは数百MBで、モデル(実測で VRAM 約13〜14GB)に比べれば小さい。

| ハーネス | 言語 | 最初に送る量(token)[1] | 起動 [2] | メモリ [2] | Windows |
|---|---|---:|---:|---:|---|
| Pi | TypeScript | 1,894 | 193 ms | 185 MB | あり |
| Cline CLI | TypeScript | 5,382 | - | - | 未確認 |
| Codex CLI | Rust | 14,768 | 68 ms | 74 MB | あり |
| OpenCode | TypeScript | 13,437(**調査用の設定では実測 約2,700**) | 2,159 ms | 873 MB(**実測 約340MB**) | あり |
| Qwen Code | TypeScript | 13,677 | - | - | 未確認 |
| jcode | Rust | - | 154 ms | 98 MB | あり |
| Goose | Rust | - | 392 ms [3] | - | あり |

- [1] TestDino、2026-10-08 測定。旧版(OpenCode 1.18、Pi 0.73 など)。ハーネスごとにモデルが違うので、5〜10%の差は誤差。
- [2] llx の開発元が Apple M5 で測定(OpenCode は旧版 1.19.5)。自社製品の宣伝を兼ねた表なので、目安。
- [3] aictrl.dev、コンテナ内で測定。この測定では Codex 471 ms、Pi 522 ms、OpenCode 2.1.0 が 926 ms。
- OpenCode の実測は v2.6.6 を画面なしで動かし、使う道具を検索・取得・ファイル操作に絞った状態。メモリは2プロセスの合計で、llama-server は含まない。
  **道具を絞り、指示文を短くすれば、重いと言われる OpenCode でも十分軽くできる。**
- jcode の「数十MB」という宣伝値は、記憶機能を切った場合の値だと指摘されている(2026-08)。

### 正答率の参考

ローカルモデル17種 x ハーネス5種の実験(2026-04、作成途中と明記)では、上位8組のうち Pi が3、OpenCode と Qwen Code が各2。
満点は Pi の1組だけ。Muse Glimmer 1.5 は含まれていない。

## 推論エンジン: ハーネスより速度への影響が大きい

いまの構成(llama.cpp、IQ3_M)は、実測で 47〜54 token/s。

| エンジン | このPCとの相性 | 注意 |
|---|---|---|
| **llama.cpp**(使用中) | 対応モデルが最も広い。画像も動作確認済み | DFlash-2 は Windows + CUDA で落ちる報告が未解決(#35402)。壊れたツール呼び出しの報告も未解決(#35250) |
| **Basalt** | RTX 50 系専用で Windows 対応。Muse 1.5 の 3.00bpw パック(重み 10.47GiB)なら、16GB に DFlash-2、画像、128K を全部載せられると公式に記載 | パックの配布者は Basalt 本体とは別。精度と速度は未検証。CHiPS 版のパックは未確認 |
| **Strata** | 大きめの MoE モデル(Qwen4-35B-A3B など)向け。同じ 5070 Ti で 150〜220 token/s という利用者報告 | v0.2.38 で Muse 1.5 に対応。実測は `strata-vs-llama.md` |
| vLLM / muse-inference | Windows で直接は動かない | 対象外 |

同じ RTX 5070 Ti で Basalt の改造版と NVFP4 を使った例は、会話 63、構造化出力 227、散文 45 token/s。
DFlash-2 の効果は内容によって大きく変わり、普通の文章では今と大差ない可能性がある。
この改造は本体に取り込まれず閉じられている(#3363)ので、試すなら公式の 3.00bpw パックのほうがよい。

## 周辺技術

| 目的 | 候補 | ひとこと |
|---|---|---|
| モデルの切り替え | llama-server のルーター機能、llama-swap | 使うのが llama.cpp だけなら内蔵機能で足りる。いまは `config.toml` で切り替えている |
| ウェブ検索 | SearXNG、OpenCode 内蔵の検索 | 内蔵検索は、検索語が外部の検索会社に渡る。気になるなら自分で動かす SearXNG |
| ページ取得 | Crawl4AI、Playwright MCP | JavaScript で表示されるページ向け。普通のページには不要 |
| 精度の測定 | promptfoo、Inspect、lm-evaluation-harness | 自作の問題で2モデルを比べるなら promptfoo が手軽そう(未検証) |

## 次に試す順番

1. **Basalt + Muse 1.5 の 3.00bpw パック**: 速度が伸びる余地が最も大きい。精度の低下も一緒に測る。
2. **Pi**: OpenCode と同じ調査・作業をさせ、結果と所要時間を比べる。
3. **llama.cpp の DFlash-2**: Windows で落ちる問題が直ってから。

## 出典

- 指示の量: https://testdino.com/blog/harness-overhead-benchmark
- 起動・メモリ: https://github.com/localixai/localix-cli 、https://techbytes.app/posts/which-coding-agent-cli-is-best-for-headless-workflow-automation/ (aictrl.dev の測定の紹介)
- jcode: https://github.com/1jehuang/jcode 、https://botmonster.com/coding/jcode-ram-usage-coding-agent-benchmark/
- 正答率: https://neuralnoise.com/2026/harness-bench-wip/
- Pi と llama.cpp: https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/llama-cpp.md 、同じ場所の nvidia-rtx-llama-cpp.md
- OpenCode: https://opencode.ai/docs/ 、Rust 版 https://github.com/anomalyco/opencode/tree/dev/packages/cli-rs
- Goose: https://github.com/aaif-goose/goose
- Local Deep Research: https://github.com/LearningCircuit/local-deep-research
- llama.cpp サーバー: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- Basalt: https://github.com/jesdga95/basalt/blob/main/docs/models/museglimmer.md 、改造例 https://github.com/HemangKumawat/glimmer-lens
- Strata の利用者報告: https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/discussions/36
- 日本語の全体像: https://qiita.com/aktsmm/items/3e3ae684c67fb701a778 、https://localllmwiki.com/guide/harnesses/
