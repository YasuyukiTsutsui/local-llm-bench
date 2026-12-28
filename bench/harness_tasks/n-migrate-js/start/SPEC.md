# 保存データの変換

`migrate(raw)` は、保存されていた JSON の文字列を受け取り、`{ data, warnings }` を返す。`data` は版 4 の形のオブジェクト。版は 1 → 2 → 3 → 4 と1段ずつ上げる。

## 各版の形
```js
// 版1(version がない)
{ "habits": ["run", "read"], "log": { "2026-1-5": ["run"] } }
// 版2
{ "version": 2, "habits": [{ "id": "h1", "name": "run" }], "records": [{ "habit": "h1", "date": "2026-01-05" }] }
// 版3
{ "version": 3, "habits": [{ "id": "h1", "name": "run", "archived": false, "target": { "type": "daily" } }],
  "records": [{ "habitId": "h1", "date": "2026-01-05", "count": 1 }] }
// 版4
{ "version": 4, "habits": { "h1": { "name": "run", "archived": false, "target": { "per": "week", "times": 7 }, "order": 0 } },
  "records": { "2026-01-05": { "h1": 1 } } }
```

## 全体の誤り(MigrationError)
| code | 場合 |
|------|------|
| `E_PARSE` | JSON として読めない |
| `E_SHAPE` | 一番外がオブジェクトでない(null、配列も)。または、その版の `habits` `log` `records` が下の形でない |
| `E_VERSION` | `version` があるのに、2 以上の整数でない |
| `E_FUTURE` | `version` が 5 以上の整数 |

調べる順: JSON として読めるか → 一番外がオブジェクトか → `version` の値(`E_VERSION` `E_FUTURE`)→ その版の形。最初に当たった1つを投げる。
必要な形: 版1は `habits` が配列、`log` がオブジェクト。版2と版3は `habits` と `records` が配列。版4は `habits` と `records` がオブジェクト(配列でない)。
版4のデータは、形を確かめるだけで中身は変えずに返す(警告なし)。

## 共通
- 返す `data` の中のオブジェクトは、すべて普通のオブジェクト(`{}` と同じ種類。`Object.create(null)` や `Map` は使わない)。
- `habits` `log` `records` `version` 以外の一番外の項目は、そのまま `data` に残す。版1の `log` は `records` に変わるので残さない。
- 警告は `{ step, code, detail }`。`step` は変換元の版(1, 2, 3)。
- 順番は、`step` の順。同じ段では、`habits` を先に(配列の順)、次に `log` か `records` を入力の順(1日の中は配列の順)。

## 版1 → 2
- `habits` の名前は前後の空白を除く。文字列でないものは捨てて `W_BAD_ENTRY`(detail: 配列の位置)。除くと空になるものは捨てて `W_EMPTY_NAME`(detail: 配列の位置)。
- 同じ名前(大文字小文字は区別しない)は、最初の1つにまとめる(表記は最初のもの)。2つ目以降は `W_DUPLICATE_NAME`(detail: その名前。空白は除いた、自分の表記)。
- 残ったものに、順に `h1` `h2` … の id を付ける。
- `log` のキーは `年-月-日`(年は4桁、月と日は1桁か2桁)。`YYYY-MM-DD` にそろえる。この形でないか実在しない日付、または値が配列でない日は、その日ごと捨てて `W_BAD_DATE`(detail: 元のキー)。
- 日の中の名前は `habits` と同じ比べ方で id にする。文字列でないものや空のものは、捨てて `W_BAD_ENTRY`(detail: その日の配列の位置)。
- `habits` にない名前は、習慣の末尾に新しく足して `W_UNKNOWN_HABIT`(detail: 名前。空白は除く)。警告は足したときの1回だけ。
- `records` は1件が `{ habit, date }`。同じ習慣の同じ日は(キーの書き方が違っても)1件にする(警告なし)。並びは `date` の順、同じ日は id の番号の順(`h2` は `h10` より前)。

## 版2 → 3
- 習慣に `archived: false` と `target: { type: "daily" }` を足す。
- 記録がオブジェクトでないか、`date` が実在する `YYYY-MM-DD` でないものは、捨てて `W_BAD_ENTRY`(detail: `records` の位置)。
- `habit` が `habits` の id にないものは、捨てて `W_UNKNOWN_HABIT`(detail: その `habit`)。1件ごとに警告する。
- 同じ `habit` と `date` の記録は1件にまとめ、`count` は元の件数。並びは最初に現れた順。

## 版3 → 4
- `habits` は id をキーにしたオブジェクトにする。値は `{ name, archived, target, order }`。`order` は配列の位置(0 始まり)。
- `target` は、`{ type: "daily" }` なら `{ per: "week", times: 7 }`。`{ type: "weekly", times: n }` なら `{ per: "week", times: n }`。`n` が 1 より小さければ 1、7 より大きければ 7 にして `W_TARGET`(detail: id)。`n` が整数でないか、`type` がほかのもの、`target` がないときは、7 にして `W_TARGET`。
- `archived` は `true` のときだけ `true`、ほかは `false`。
- 記録がオブジェクトでないか、`date` が実在する `YYYY-MM-DD` でないものは `W_BAD_ENTRY`、`habitId` が習慣にないものは `W_UNKNOWN_HABIT`(detail: その `habitId`)、`count` が1以上の整数でないものは `W_BAD_COUNT`。この順に調べて、最初の1つだけ警告して捨てる。`W_BAD_ENTRY` `W_BAD_COUNT` の detail は `records` の位置。
- 残った記録は `records[date][habitId] = count`。同じ日の同じ習慣が複数あれば、`count` を足す。記録のない日は作らない。

版2と版3の `habits` の要素は、正しい形であるとしてよい(版3の `target` と `archived` を除く)。
