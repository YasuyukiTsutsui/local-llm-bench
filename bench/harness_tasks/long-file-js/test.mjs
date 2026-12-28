import fs from "node:fs";
import assert from "node:assert/strict";
const _checks = [];
const check = (name, fn) => _checks.push([name, fn]);
const load = (p) => import("/w/" + p);
const eq = (got, want, label = "") => assert.deepStrictEqual(got, want, `${label} 期待 ${JSON.stringify(want)} / 実際 ${JSON.stringify(got)}`);

const make = async (text = "a\nb\nc\nd\ne\nf\ng", options) => new (await load("editor.js")).Editor(text, options);
const text = (e) => e.lines.join("");
const P = (line, col) => ({ line, col });

check("下へ1行", async () => {
  const e = await make();
  e.setCursor(1, 1);
  eq(e.moveLines(1), true);
  eq(text(e), "acbdefg");
  eq(e.cursor, P(2, 1));
});
check("上へ複数行の選択", async () => {
  const e = await make("aa\nbb\ncc\ndd");
  e.select(P(3, 1), P(2, 1));
  e.moveLines(-1);
  eq(e.lines, ["aa", "cc", "dd", "bb"]);
  eq([e.anchor, e.cursor], [P(2, 1), P(1, 1)]);
});
check("端では何も変えない", async () => {
  const e = await make();
  let events = 0;
  e.onChange(() => events++);
  e.setCursor(0, 0);
  eq(e.moveLines(-1), false);
  e.setCursor(6, 0);
  eq(e.moveLines(1), false);
  eq([text(e), events, e.isModified(), e.undo()], ["abcdefg", 0, false, false]);
});
check("端の空振りは redo を消さない", async () => {
  const e = await make();
  e.insert("x");
  e.undo();
  e.setCursor(0, 0);
  e.moveLines(-1);
  eq(e.redo(), true);
});
check("delta の検査", async () => {
  const e = await make();
  for (const d of [0, 2, -2, "1", undefined]) assert.throws(() => e.moveLines(d), RangeError, `delta=${d}`);
  eq(text(e), "abcdefg");
});
check("選択の終わりが行頭(下へ)", async () => {
  const e = await make();
  e.select(P(1, 0), P(3, 0));
  e.moveLines(1);
  eq(text(e), "adbcefg");
  eq([e.anchor, e.cursor], [P(2, 0), P(4, 0)]);
  e.moveLines(1);
  eq(text(e), "adebcfg", "2回目");
});
check("選択の端が最終行を超える", async () => {
  const e = await make("aa\nbb\ncc");
  e.select(P(1, 0), P(2, 0));
  e.moveLines(1);
  eq(e.lines, ["aa", "cc", "bb"]);
  eq([e.anchor, e.cursor], [P(2, 0), P(2, 2)]);
});
check("しおりは行と一緒に動く", async () => {
  const e = await make();
  for (const n of [1, 3, 5]) e.toggleBookmark(n);
  e.select(P(1, 0), P(2, 1));
  e.moveLines(1);
  eq(text(e), "adbcefg");
  eq(e.getBookmarks(), [1, 2, 5]);
});
check("折りたたみの見出しから全体を動かす", async () => {
  const e = await make();
  e.fold(1, 3);
  e.toggleBookmark(2);
  e.setCursor(1, 0);
  e.moveLines(1);
  eq(text(e), "aebcdfg");
  eq(e.folds, [{ start: 2, end: 4 }]);
  eq(e.getBookmarks(), [3]);
  eq(e.cursor, P(2, 0));
  eq(e.visibleLines().map((r) => r.text).join(""), "aebfg");
});
check("折りたたみを飛び越す(上へ)", async () => {
  const e = await make();
  e.fold(1, 3);
  e.toggleBookmark(3);
  e.setCursor(4, 0);
  e.moveLines(-1);
  eq(text(e), "aebcdfg");
  eq(e.folds, [{ start: 2, end: 4 }]);
  eq(e.getBookmarks(), [4]);
  eq(e.cursor, P(1, 0));
});
check("折りたたみ同士", async () => {
  const e = await make();
  e.fold(0, 1);
  e.fold(2, 4);
  e.setCursor(0, 0);
  e.moveLines(1);
  eq(text(e), "cdeabfg");
  eq(e.folds, [{ start: 0, end: 2 }, { start: 3, end: 4 }]);
});
check("選択が折りたたみの見出しにかかる", async () => {
  const e = await make();
  e.fold(2, 4);
  e.select(P(1, 0), P(2, 1));
  e.moveLines(-1);
  eq(text(e), "bcdeafg");
  eq(e.folds, [{ start: 1, end: 3 }]);
});
check("折りたたみで下に行けない", async () => {
  const e = await make();
  e.fold(4, 6);
  e.setCursor(4, 0);
  eq(e.moveLines(1), false);
  eq(e.folds, [{ start: 4, end: 6 }]);
});
check("undo と redo", async () => {
  const e = await make();
  e.fold(1, 3);
  e.toggleBookmark(4);
  e.setCursor(4, 1);
  e.moveLines(-1);
  eq(e.undo(), true);
  eq([text(e), e.folds, e.getBookmarks(), e.cursor], ["abcdefg", [{ start: 1, end: 3 }], [4], P(4, 1)]);
  eq(e.redo(), true);
  eq([text(e), e.folds, e.getBookmarks(), e.cursor], ["aebcdfg", [{ start: 2, end: 4 }], [1], P(1, 1)]);
});
check("読み取り専用", async () => {
  const e = await make("a\nb", { readOnly: true });
  assert.throws(() => e.moveLines(1), /read only/);
  eq(text(e), "ab");
});
check("通知・未保存・検索結果", async () => {
  const e = await make();
  const events = [];
  e.onChange((ev) => events.push(ev.type));
  eq(e.find("b"), [{ line: 1, col: 0 }]);
  e.setCursor(1, 0);
  e.moveLines(1);
  eq(events, ["moveLines"]);
  eq(e.isModified(), true);
  eq(e.matches(), [{ line: 2, col: 0 }]);
  e.undo();
  eq(e.isModified(), false);
});
check("トランザクション", async () => {
  const e = await make();
  const events = [];
  e.onChange((ev) => events.push(ev.type));
  e.transaction(() => { e.moveLines(1); e.moveLines(1); });
  eq([text(e), events], ["bcadefg", ["transaction"]]);
  e.undo();
  eq(text(e), "abcdefg");
});
check("マクロ", async () => {
  const e = await make();
  e.startRecording();
  e.moveLines(1);
  eq(e.stopRecording(), 1);
  e.setCursor(3, 0);
  e.playMacro();
  eq(text(e), "bacedfg");
});
check("既存の動きが変わっていない", async () => {
  const e = await make("a\nb\nc");
  e.toggleBookmark(2);
  e.fold(1, 2);
  e.setCursor(0, 0);
  e.duplicateLines();
  eq([text(e), e.getBookmarks(), e.folds], ["aabc", [3], [{ start: 2, end: 3 }]]);
  e.deleteLines();
  eq([text(e), e.getBookmarks()], ["abc", [2]]);
});


const _write = process.stdout.write.bind(process.stdout);
const _exit = process.exit.bind(process);
process.stdout.write = () => true;
process.stderr.write = () => true;
for (const k of ["log", "error", "warn", "info", "debug"]) console[k] = () => {};
process.exit = (c) => { throw new Error(`process.exit(${c}) が呼ばれた`); };
process.on("uncaughtException", () => {});
process.on("unhandledRejection", () => {});
const _lines = [];
let _ok = true;
for (const [name, fn] of _checks) {
  try {
    await fn();
    _lines.push(`CHECK ok ${name}`);
  } catch (e) {
    _ok = false;
    _lines.push(`CHECK ng ${name}: ${String(e?.message ?? e).replace(/\s+/g, " ").slice(0, 90)}`);
  }
}
_lines.push(_ok ? "ALL_OK" : "SOME_NG");
_write("\n" + _lines.join("\n") + "\n", () => _exit(_ok ? 0 : 1));
