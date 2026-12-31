"""results.jsonl から、1ページのまとめ(summary.html)を作る。AI は使わない。 python bench/report.py results/work-bench"""
import html
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "scripts"))
from osdep import host_label  # noqa: E402

LEVEL = {1: "やさしい", 2: "ふつう", 3: "難しい"}
CSS = """body{font:15px/1.7 "Yu Gothic UI",Meiryo,sans-serif;max-width:1080px;margin:32px auto;padding:0 16px;color:#1f2937;background:#fff}
h1{font-size:24px}h2{font-size:19px;margin-top:36px;border-bottom:1px solid #d1d5db}table{border-collapse:collapse;width:100%}
th,td{border:1px solid #d1d5db;padding:6px 10px;text-align:left;vertical-align:top}th{background:#f3f4f6}
.go{background:#bbf7d0}.mid{background:#fef08a}.no{background:#fecaca}.na{color:#6b7280}
pre{white-space:pre-wrap;background:#f9fafb;border:1px solid #e5e7eb;padding:10px;font-size:13px}small{color:#6b7280}"""


def verdict(rs):
    """(class, 文) 1回目で全部合格なら任せられる、直させて半分以上合格なら確認すれば使える。"""
    first = sum(r["tries"][0]["ok"] for r in rs)
    final = sum(r["tries"][-1]["ok"] for r in rs)
    n = len(rs)
    if n < 2:
        c, t = "", "回数不足"
    elif final == n and first >= n * 2 / 3:
        c, t = "go", "任せられる"
    elif final >= n / 2:
        c, t = "mid", "確認すれば使える"
    else:
        c, t = "no", "まだ無理"
    return c, f"<b>{t}</b><br>1回目 {first}/{n}、最終 {final}/{n}<br><small>中央値 {statistics.median(r['seconds'] for r in rs):.0f}秒" + (
        f"、打ち切り {cut}件" if (cut := sum(not r['tries'][-1]['ok'] and r['tries'][-1].get('cut', False) for r in rs)) else "") + "</small>"


def build(out):
    out = Path(out)
    rows = [json.loads(l) for l in (out / "results.jsonl").read_text(encoding="utf-8").splitlines() if l.endswith("}")] if (out / "results.jsonl").exists() else []
    good = list({(r["model"], r["task"], r["round"]): r for r in rows if not r.get("error")}.values())
    ok = {(r["model"], r["task"], r["round"]) for r in good}
    errors = {(r["model"], r["task"], r["round"]): r for r in rows if r.get("error") and (r["model"], r["task"], r["round"]) not in ok}
    models = sorted({r["model"] for r in good}, reverse=True)
    e = html.escape
    cell, task = defaultdict(list), defaultdict(list)
    for r in good:
        cell[r["cat"], r["level"], r["model"]].append(r)
        task[r["cat"], r["level"], r["task"], r["model"]].append(r)
    head = "".join(f"<th>{e(m)}</th>" for m in models)
    hosts = sorted({host_label(r.get("host")) for r in good} - {None})
    h = [f"<!doctype html><html lang=ja><meta charset=utf-8><title>作業検証のまとめ</title><style>{CSS}</style><h1>ローカルモデルの作業検証</h1>",
         f"<p>採点済み {len(good)}件、環境の失敗(採点から除外){len(errors)}件。</p>",
         *(f"<p>測った機械: {e(x)}</p>" for x in hosts),
         "<p><span class=go>任せられる</span>=全部最終合格し、うち3分の2以上が1回目で合格。<span class=mid>確認すれば使える</span>=不合格の理由を見せて直させると、半分以上が合格。<span class=no>まだ無理</span>=それ未満。"
         "<br><small>自動で採点。レビュー、画像、投資判断は1回勝負。文章は形式と必須項目だけの採点で、読みやすさは見ていない。回数が少ないので、小さな差は偶然の範囲。</small></p>",
         f"<h2>分野と難しさ</h2><table><tr><th>分野</th><th>難しさ</th>{head}</tr>"]
    for c, l in sorted({k[:2] for k in cell}):
        h.append(f"<tr><td>{e(c)}</td><td>{LEVEL[l]}</td>")
        for m in models:
            k, t = verdict(cell[c, l, m]) if cell[c, l, m] else ("na", "未実施")
            h.append(f"<td class='{k}'>{t}</td>")
        h.append("</tr>")
    h.append(f"</table><h2>課題ごと</h2><table><tr><th>課題</th>{head}</tr>")
    for c, l, t in sorted({k[:3] for k in task}):
        h.append(f"<tr><td>{e(t)}<br><small>{e(c)}・{LEVEL[l]}</small></td>")
        for m in models:
            rs = sorted(task[c, l, t, m], key=lambda r: r["round"])
            h.append("<td>" + "<br>".join(f"{'○' if r['tries'][-1]['ok'] else '×'} {len(r['tries'])}回 {r['seconds']:.0f}秒"
                                          + ("" if r["tries"][-1]["ok"] else f" <small>{e(r['tries'][-1]['note'].strip().splitlines()[-1][:140] if r['tries'][-1]['note'].strip() else '')}</small>") for r in rs) + "</td>")
        h.append("</tr>")
    h.append("</table><h2>書いた文章(質は人が判断)</h2>")
    for r in sorted((r for r in good if r["cat"] == "日本語の文章"), key=lambda r: (r["task"], r["round"], r["model"])):
        h.append(f"<details><summary>{e(r['task'])} / {e(r['model'])} / {r['round']}周目 {'○' if r['tries'][-1]['ok'] else '×'}</summary><pre>{e(r['output'].get('answer.txt', '(なし)'))}</pre></details>")
    if errors:
        h.append("<h2>環境の失敗</h2><pre>" + e("\n".join(f"{' / '.join(map(str, k))}: {r['error'][:300]}" for k, r in errors.items())) + "</pre>")
    (out / "summary.html").write_text("".join(h) + "</html>", encoding="utf-8")


if __name__ == "__main__":
    build(sys.argv[1])
