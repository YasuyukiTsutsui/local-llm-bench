# 繰り返し予定の仕様

時刻はすべて同じ地域のもので、時差や夏時間は考えない。日付は `"YYYY-MM-DD"`(実在する日)、時刻は `"HH:MM"`(00:00〜23:59)。

## 予定
```js
{
  id: "a", title: "朝会",
  date: "2026-03-02",      // 繰り返しの起点
  time: "09:00",
  duration: 30,            // 分。1以上の整数
  repeat: { freq: "weekly", interval: 1, days: ["MO", "FR"], count: 10 },   // なくてもよい
  exceptions: ["2026-03-06"],                                              // なくてもよい
  overrides: { "2026-03-09": { time: "10:00", title: "拡大朝会" } },        // なくてもよい
}
```

## 繰り返し
`repeat` がなければ、`date` の1回だけ。
- `freq: "daily"`: `date` から `interval` 日ごと。
- `freq: "weekly"`: 週は月曜始まり。`date` を含む週から `interval` 週ごとの週で、`days`(`"MO" "TU" "WE" "TH" "FR" "SA" "SU"`)の曜日。`days` を省くと `date` の曜日だけ。`date` より前の日は含めない。`date` の曜日が `days` になければ、`date` の日は回にならない。`days` の並び順は関係なく、同じ曜日が2回書いてあっても1回と同じ。
- `freq: "monthly"`: `date` の月から `interval` か月ごとの、`date` と同じ日。その日がない月は飛ばす(回として数えない)。
- `interval` の省略時は 1。
- `count`: 起点から数えた回数の上限。`from` `to` には関係ない。`until`: この日まで(当日を含む)。両方は指定できない。どちらもなければ終わりなし。

## 例外と変更
- ここまでの決まりで決まる日を「元の日付」と呼ぶ。`exceptions` と `overrides` は元の日付で指定する。
- `exceptions` の日の回はなくなる。
- `overrides[元の日付]` は、その回の `date` `time` `duration` `title` のうち、書いた項目だけを置き換える。`cancelled: true` ならその回はなくなる。
- 同じ日が `exceptions` にもあれば、`exceptions` が勝つ(回はなくなる)。
- 繰り返しにない日の `exceptions` `overrides` は無視する。
- なくした回、移動した回も、`count` の1回に数える(代わりの回は増えない)。`until` は元の日付で判定する。

## expand(events, from, to)
`from` から `to` まで(両端を含む)の回を配列で返す。
- 1件は `{ id, originalDate, date, time, duration, title }`(この6つのキーだけ)。
- 範囲に入るかは、変更後の `date`(開始日)で決める。範囲の外から移動してきた回は含め、範囲の外へ移動した回は含めない。
- 並びは `date`、`time`、`id` の順(`id` は `<` での文字列比較)。
- `from` `to` が日付として正しくないか、`from` が `to` より後なら `RangeError`。
- 引数は書き換えない。

## conflicts(events, from, to)
`expand(events, from, to)` の回のうち、時間が重なる2つの組を `[[x, y], ...]` で返す。
- 回の時間は、開始から `duration` 分後まで。終わりの瞬間は含まない(9:00〜9:30 と 9:30〜 は重ならない)。日をまたぐ回もある。
- 同じ予定の回どうしでも、重なれば組にする。
- `x` は `expand` の並びで `y` より前。組は `x` の並び順、同じなら `y` の並び順。

## 誤り
正しくない予定が1つでもあれば、`ScheduleError` を投げる(範囲の外の予定でも)。`code` は次のとおり。
- `E_DATE`: `date`、`until`、`exceptions` の要素、`overrides` のキーか `date` が正しい日付でない。
- `E_TIME`: `time`(`overrides` の中も)が正しくない。
- `E_DURATION`: `duration`(`overrides` の中も)が1以上の整数でない。
- `E_REPEAT`: `freq` が上の3つでない、`interval` や `count` が1以上の整数でない、`count` と `until` の両方がある、`days` が空か知らない曜日を含む、`weekly` でないのに `days` がある。
