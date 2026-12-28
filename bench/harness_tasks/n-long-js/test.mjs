import fs from "node:fs";
import assert from "node:assert/strict";
const _checks = [];
const check = (name, fn) => _checks.push([name, fn]);
const load = (p) => import("/w/" + p);
const eq = (got, want, label = "") => assert.deepStrictEqual(got, want, `${label} 期待 ${JSON.stringify(want)} / 実際 ${JSON.stringify(got)}`);

const M = () => load("sheet.js");
async function make(cells = {}, options) {
  const { Sheet } = await M();
  return Sheet.fromJSON({ cells }, options);
}
const raws = (s) => s.toJSON().cells;
async function throwsNamed(fn, name, s) {
  const before = JSON.stringify(s.toJSON());
  assert.throws(fn, (e) => e.name === name, `${name} にならない`);
  eq([JSON.stringify(s.toJSON()), s.isModified()], [before, false], "失敗なのに変わった");
}

check("セルが下へ動く", async () => {
  const s = await make({ A1: "1", A2: "2", B3: "x" });
  s.insertRows(2);
  eq(raws(s), { A1: "1", A3: "2", B4: "x" });
  s.insertRows(1, 3);
  eq(raws(s), { A4: "1", A6: "2", B7: "x" });
});
check("参照と計算", async () => {
  const s = await make({ A1: "1", A2: "2", A3: "3", B1: "=A3*10", C9: "=A1+A2+A$2+$A3" });
  eq(s.getValue("B1"), 30);
  s.insertRows(2, 2);
  eq(raws(s), { A1: "1", A4: "2", A5: "3", B1: "=A5*10", C11: "=A1+A4+A$4+$A5" });
  eq([s.getValue("B1"), s.getValue("C11")], [30, 8]);
});
check("範囲の伸びと移動", async () => {
  const s = await make({ A2: "1", A3: "2", A4: "4", D1: "=SUM(A2:A4)", E1: "=SUM( a4 : $a$2 )" });
  s.insertRows(5);
  eq(s.getRaw("D1"), "=SUM(A2:A4)");
  s.insertRows(4);
  eq([s.getRaw("D1"), s.getRaw("E1")], ["=SUM(A2:A5)", "=SUM( a5 : $a$2 )"]);
  s.insertRows(2);
  eq([s.getRaw("D1"), s.getRaw("E1")], ["=SUM(A3:A6)", "=SUM( a6 : $a$3 )"]);
  eq(s.getValue("D1"), 7);
});
check("文字列と関数名は変えない", async () => {
  const s = await make({ A5: '="A1 は "" A2 "&a1& LOG10(100)+ATAN2(1,0)', A6: "A3 のメモ" });
  s.insertRows(1);
  eq(raws(s), { A6: '="A1 は "" A2 "&a2& LOG10(100)+ATAN2(1,0)', A7: "A3 のメモ" });
});
check("最終行で止める", async () => {
  const s = await make({ B1: "=SUM(A1:A1000)+A999", C1: "=A$1000" });
  s.insertRows(10, 5);
  eq([s.getRaw("B1"), s.getRaw("C1")], ["=SUM(A1:A1000)+A1000", "=A$1000"]);
});
check("押し出しは失敗", async () => {
  const { Sheet } = await M();
  for (const data of [{ cells: { A999: "1" } }, { formats: { C999: { bold: true } } }, { comments: { Z999: "m" } }]) {
    const s = Sheet.fromJSON(data);
    await throwsNamed(() => s.insertRows(1, 2), "RangeError", s);
  }
  const s = await make({ A999: "1" });
  s.insertRows(1);
  eq(s.getRaw("A1000"), "1");
});
check("引数の誤り", async () => {
  const s = await make({ A1: "1" });
  for (const [at, n] of [[0, 1], [1001, 1], [1.5, 1], ["2", 1], [1, 0], [1, -1], [1, 1.5]]) await throwsNamed(() => s.insertRows(at, n), "RangeError", s);
  eq(s.undo(), false);
});
check("書式とコメント", async () => {
  const s = await make();
  s.setFormat("A2:B2", { bold: true });
  s.setFormat("A3", { color: "red" });
  s.setComment("A3", "注");
  s.insertRows(3, 2);
  eq([s.getFormat("A2"), s.getFormat("A3"), s.getFormat("B4"), s.getFormat("A5"), s.getFormat("C3")], [{ bold: true }, { bold: true }, { bold: true }, { color: "red" }, {}]);
  eq([s.getComment("A5"), s.getComment("A3"), s.getComment("A4")], ["注", "", ""]);
  s.insertRows(1);
  eq([s.getFormat("A1"), s.getFormat("A3")], [{}, { bold: true }]);
});
check("高さと非表示と固定", async () => {
  const s = await make();
  s.setRowHeight(2, 40);
  s.setRowHeight(5, 50);
  s.hideRows(4, 5);
  s.freezeRows(3);
  s.insertRows(4, 2);
  eq([s.getRowHeight(2), s.getRowHeight(5), s.getRowHeight(7), s.frozenRows], [40, 20, 50, 3]);
  eq([4, 5, 6, 7].map((r) => s.isRowHidden(r)), [false, false, true, true]);
  s.insertRows(3);
  eq([s.getRowHeight(2), s.frozenRows], [40, 4]);
});
check("名前つき範囲", async () => {
  const s = await make({ A2: "5", A3: "6", C1: "=SUM(data)", C2: "=top" });
  s.defineName("Data", "A2:A3");
  s.defineName("top", "A1");
  s.defineName("tail", "B1:B1000");
  s.insertRows(3);
  eq([s.getName("data"), s.getName("top"), s.getName("tail")], ["A2:A4", "A1:A1", "B1:B1000"]);
  eq([s.getValue("C1"), s.getRaw("C1")], [11, "=SUM(data)"]);
});
check("保護の内側は失敗", async () => {
  const { Sheet } = await M();
  const s = Sheet.fromJSON({ cells: { A1: "1" }, protectedRanges: ["C3:D5"] });
  await throwsNamed(() => s.insertRows(4), "ProtectedError", s);
  await throwsNamed(() => s.insertRows(5, 2), "ProtectedError", s);
});
check("保護の端と移動", async () => {
  const { Sheet } = await M();
  const s = Sheet.fromJSON({ cells: { A1: "1" }, protectedRanges: ["C3:D5"] });
  s.insertRows(3);
  eq(s.toJSON().protectedRanges, ["C4:D6"]);
  s.insertRows(7);
  eq(s.toJSON().protectedRanges, ["C4:D6"]);
  eq([s.isProtected("C4"), s.isProtected("C3")], [true, false]);
});
check("カーソルと選択", async () => {
  const s = await make();
  s.select("B2", "C4");
  s.insertRows(3, 2);
  eq([s.anchor, s.cursor, s.selection()], ["B2", "C6", "B2:C6"]);
  s.setCursor("A6");
  s.insertRows(6);
  eq([s.anchor, s.cursor], [null, "A7"]);
});
check("undo と redo", async () => {
  const s = await make({ A1: "1", A2: "=A1+1" });
  s.setRowHeight(2, 30);
  s.markSaved();
  const before = s.toJSON();
  s.insertRows(1);
  const after = s.toJSON();
  eq([s.isModified(), after.cells], [true, { A2: "1", A3: "=A2+1" }]);
  eq(s.undo(), true);
  eq([s.toJSON(), s.isModified(), s.getValue("A2"), s.getValue("A3")], [before, false, 2, null]);
  s.redo();
  eq([s.toJSON(), s.getValue("A3")], [after, 2]);
});
check("通知と読み取り専用", async () => {
  const s = await make({ A1: "1" });
  const events = [];
  s.onChange((e) => events.push(e));
  s.insertRows(2);
  eq(events, [{ type: "insertRows", at: 2, count: 1 }]);
  const r = await make({ A1: "1" }, { readOnly: true });
  await throwsNamed(() => r.insertRows(1), "ReadOnlyError", r);
});
check("batch の中", async () => {
  const s = await make({ A1: "1" });
  const events = [];
  s.onChange((e) => events.push(e.type));
  s.batch(() => {
    s.insertRows(1);
    s.setCell("A1", "=A2+1");
    eq(s.getValue("A1"), 2);
  });
  eq(events, ["batch"]);
  s.undo();
  eq(raws(s), { A1: "1" });
  assert.throws(() => s.batch(() => {
    s.insertRows(1);
    throw new Error("x");
  }));
  eq(raws(s), { A1: "1" });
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
