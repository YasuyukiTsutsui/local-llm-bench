# arXiv AI系・ローカルAI活用につながる論文 (2026-12-23〜24 UTC)

調査日: 2026-12-24. arXiv API (cs.AI / cs.LG / cs.CL / cs.CV / cs.RO) で
`submittedDate` 降順の最新40件を確認。以下は「ローカルで動く・速い・省メモリ・
自宅PC/小型GPUでも再現できる」観点で選んだもの。

## 優先: ローカル高速化・省メモリ

1. **KVQSA: Lightweight Query-Selective Attention Heads for Zero-Backbone-Training
   Local Long-Context LLM Acceleration** — arXiv:2612.38596
   長文推論のボトルネックは KVキャッシュの帯域。追加学習なしの選択的Attentionで
   ローカル長文を速くする。llama.cpp への移植候補として最有力。

2. **FlashAdapter-KV: Post-Training Cross-Layer Latent Indexing for SSD-Based
   Sparse Attention Serving** — arXiv:2612.39343
   KVキャッシュをGPU HBM外・NVMe SSDに逃がし、レイテンシを隠す。
   自宅PCのSSD内蔵KVとしてそのまま使える発想。

3. **Profiling Batch-1 Serving for a Frozen 552B Sparse MoE** — arXiv:2612.38926
   552B MoEを batch=1・冷えたプロンプトで測った実測。帯域律速の壁を数値で示す。
   「大きいモデルを1件ずつ・低レイテンシで」は自宅サーバ設計の参考になる。

4. **Beyond Fixed Budgets: Efficient KV Cache Eviction via Adaptive Top-p (ATP)**
   — arXiv:2612.38937
   KVキャッシュを適応的に間引いて、文脈長をメモリ制約から解放する。

5. **Reusing Parallel Drafters Across Models and Tokenizers for Speculative
   Decoding (DraftPort)** — arXiv:2612.39087
   別モデルで学習した drafter を流用できる推測デコード。llama.cpp の
   speculative decoding の drafter 共用に直結。

6. **Where to Place a Rank-One Update in a Frozen Looped Language Model**
   — arXiv:2612.39444
   凍結済みループ型LMに rank-1 だけ足す位置の実験。Looped LM (反復ブロック) の
   ローカル微調整の手がかり。

7. **Less Precision, Less Forgetting: How Weight Precision Shapes Skill Retention
   During LLM Fine-Tuning** — arXiv:2612.39602
   重み精度を落とすと旧スキル保持が改善する。量子化/低精度fine-tuneの根拠。

8. **Characterizing and Optimizing LLM Serving on Chiplet GPUs** — arXiv:2612.39729
   小型チップレットGPUでのLLM serving特性。低消費電力ローカル推論の候補。

## 観察: ローカルエージェント運用

9. **The Harness: One Agent Harness for Anything that Acts** — arXiv:2612.39739
   行動するエージェント共通ハーネス。bench/away.py 類似の運用設計の参考。

10. **Session Master Kit: Running a Long-Lived Autonomous Loop** — arXiv:2612.39690
    長時間自律ループの実行基盤。無人実行 (away.py) の継続運用に。

11. **Don't Just Flag Errors, Show Models a Way Forward - SteerGen** — arXiv:2612.39241
    エージェントの誤りを「直し方つき」で返すガードレール。ローカル検証ループに。

12. **WebsiteBench: Can AI Agents Rebuild Websites Through Browser Exploration?**
    — arXiv:2612.39766
    ブラウザ探索でWebサイトを再構築できるか。playwright-cli 運用の評価指標候補。

## 注意

- 掲載日は arXiv API の `updated` (UTC)。JSTでは 12/24 朝〜昼の投稿が中心。
- タイトル・要旨のみで選定 (全文未読)。採用前に要旨で確認すること。
- 「ローカル」という語がタイトルに無いものは、要旨で「consumer / workstation /
  SSD / batch-1 / frozen」等を確認して採用。
