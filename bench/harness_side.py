"""harness_bench.py の計測とは別の、変更案の副作用の確認。Strata の既定を medium にして動かし、
1. 音声入力の整形(hub.Llm.polish と同じ問い合わせ)が、打ち切られずに時間内に終わるか
2. 種(seed)を付けない同じ依頼が、毎回同じ答えになるか
を見る。結果は results/harness-bench/side.json。

基準(2026-12-28 10:31、結果を見る前に決めた): 整形は、10文×2回の20回で、打ち切り(length)0回かつ20秒超え0回なら問題なし。
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_bench as hb  # noqa: E402

RAW = ["えーとローカルのタブで家計簿アプリを作ってほしいんだけど予算の機能もつけて",
       "この関数なんかおかしいから直してもらえますか",
       "あのさっきのテスト全部通ったかどうか確認してもらっていいですか",
       "えっと検証はこのまま続けてください",
       "データのファイル読んで月ごとの合計を出してグラフにして",
       "まあ1.6倍で43パーセントから70パーセントになるなら全然いいんじゃないですか",
       "ボタンの色をもうちょっと濃い青にしてあと文字を大きくして",
       "ストラタとバサルトの違いを簡単に教えてください",
       "いやそうじゃなくてコンフィグの方を先に見てほしいんですよね",
       "あー終わったらコミットしといてもらえますかプッシュはしなくていいです"]


def ask(body):
    t0 = time.time()
    req = urllib.request.Request(f"http://127.0.0.1:{hb.ENGINE}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        d = json.load(r)
    c = d["choices"][0]
    return {"sec": round(time.time() - t0, 1), "end": c.get("finish_reason"), "out": (d.get("usage") or {}).get("completion_tokens"), "text": c["message"].get("content")}


def main():
    hb.ARMS["base"] = dict(hb.MED)      # このプロセスの中だけ。サーバーの既定を medium にする
    _, conf = hb.settings_for("base")()
    guide = (hb.ROOT / "local_mode/polish.md").read_text(encoding="utf-8")
    server, got = hb.Server(), {"polish": {}, "seed": {}}
    server.up()
    try:
        for name, extra in (("既定(medium)", {}), ("polish_args で low", {"reasoning_effort": "low"})):
            rows = got["polish"][name] = []
            for rep in range(2):
                for i, raw in enumerate(RAW):
                    rows.append({"raw": raw, **ask({"model": conf["model"], "temperature": 0.2, "max_tokens": conf["polish_think"] + len(raw) * 2, "seed": 1000 * rep + i + 1,
                                                     "chat_template_kwargs": {"enable_thinking": False}, **extra,
                                                     "messages": [{"role": "system", "content": guide}, {"role": "user", "content": f"<用語>\n\n</用語>\n<音声>\n{raw}\n</音声>"}]})})
            print(name, "打ち切り", sum(r["end"] == "length" for r in rows), "20秒超え", sum(r["sec"] > 20 for r in rows),
                  "秒の中央", sorted(r["sec"] for r in rows)[10], "最大", max(r["sec"] for r in rows), "トークン最大", max(r["out"] or 0 for r in rows), flush=True)
        q = {"model": conf["model"], "max_tokens": 3000, "reasoning_effort": "low", "messages": [{"role": "user", "content": "猫を主人公にした、三文だけの短い話を書いてください。"}]}
        got["seed"]["種なし"] = [ask(q) for _ in range(4)]
        got["seed"]["種を毎回変える"] = [ask({**q, "seed": n}) for n in (11, 22, 33, 44)]
        for k, v in got["seed"].items():
            print(k, "4回のうち違う答え", len({r["text"] for r in v}), flush=True)
    finally:
        server.down()
        (hb.OUT / "side.json").write_text(json.dumps(got, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
