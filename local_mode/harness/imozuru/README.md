https://github.com/MaryCache/imozuru の `skills/imozuru/scripts` から、原文の取得と検査(`fetch.py`)、論文の引用たどり(`chain.py`)、
その共通部(`_core.py`)だけを写したもの。版は `e908806`(2026-12-15)、MIT License(同じ場所の `LICENSE`)。中身は変えていない。

本体の手順書は、検索役を同時に2本動かす前提で、読むだけで約1.4万トークンある。文脈が 48K で同時に1つしか動かないモデルには合わないので、
手順は `../recipes/research.md` に短く書き直した。
