schedule.mjs に、繰り返し予定の展開を SPEC.md のとおりに作ってください。今は繰り返しのない予定しか扱えません。公開するのは `expand(events, from, to)`、`conflicts(events, from, to)`、`ScheduleError`(`code` を持つ)です。ESM のまま、外部パッケージは使いません。
