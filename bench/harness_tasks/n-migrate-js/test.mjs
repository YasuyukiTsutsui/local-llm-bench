import fs from "node:fs";
import assert from "node:assert/strict";
const _checks = [];
const check = (name, fn) => _checks.push([name, fn]);
const load = (p) => import("/w/" + p);
const eq = (got, want, label = "") => assert.deepStrictEqual(got, want, `${label} 期待 ${JSON.stringify(want)} / 実際 ${JSON.stringify(got)}`);

const M = () => load("migrate.mjs");
const go = async (d) => (await M()).migrate(JSON.stringify(d));
const W = (step, code, detail) => ({ step, code, detail });
const H = (name, order, times = 7, archived = false) => ({ name, archived, target: { per: "week", times }, order });
async function errors(rows) {
  const { migrate, MigrationError } = await M();
  for (const [raw, code] of rows) assert.throws(() => migrate(raw), (e) => e instanceof MigrationError && e.code === code, `${raw} が ${code} にならない`);
}
const v3 = (habits, records) => ({ version: 3, habits, records });
const h3 = (id, target = { type: "daily" }, more = {}) => ({ id, name: id, archived: false, target, ...more });

check("版1の基本", async () => {
  eq(await go({ habits: ["run", "read"], log: { "2026-1-5": ["read", "run"], "2026-01-06": [] } }), {
    data: { version: 4, habits: { h1: H("run", 0), h2: H("read", 1) }, records: { "2026-01-05": { h1: 1, h2: 1 } } },
    warnings: [],
  });
});
check("名前の空白と重複", async () => {
  const r = await go({ habits: [" Run ", "  ", "run", 5, "read"], log: { "2026-02-01": ["RUN", " read "] } });
  eq(r.data.habits, { h1: H("Run", 0), h2: H("read", 1) });
  eq(r.data.records, { "2026-02-01": { h1: 1, h2: 1 } });
  eq(r.warnings, [W(1, "W_EMPTY_NAME", 1), W(1, "W_DUPLICATE_NAME", "run"), W(1, "W_BAD_ENTRY", 3)]);
});
check("悪い日付", async () => {
  const r = await go({ habits: ["a"], log: { "2026-2-29": ["a"], "26-1-1": ["a"], "2028-2-29": ["a"], "2026-03-01": "a", "2026-004-1": ["a"] } });
  eq(Object.keys(r.data.records), ["2028-02-29"]);
  eq(r.warnings, ["2026-2-29", "26-1-1", "2026-03-01", "2026-004-1"].map((k) => W(1, "W_BAD_DATE", k)));
});
check("知らない習慣を足す", async () => {
  const r = await go({ habits: ["a"], log: { "2026-01-02": [" Swim ", "", "a"], "2026-01-01": ["swim", null] } });
  eq(r.data.habits, { h1: H("a", 0), h2: H("Swim", 1) });
  eq(r.data.records, { "2026-01-01": { h2: 1 }, "2026-01-02": { h1: 1, h2: 1 } });
  eq(r.warnings, [W(1, "W_UNKNOWN_HABIT", "Swim"), W(1, "W_BAD_ENTRY", 1), W(1, "W_BAD_ENTRY", 1)]);
});
check("版1の同じ日のまとめ", async () => {
  const r = await go({ habits: ["a"], log: { "2026-1-5": ["a", "A"], "2026-01-05": ["a"] } });
  eq(r.data.records, { "2026-01-05": { h1: 1 } });
  eq(r.warnings, []);
});
check("版2の件数", async () => {
  const d = { version: 2, habits: [{ id: "x", name: "走る" }], records: [{ habit: "x", date: "2026-01-02" }, { habit: "x", date: "2026-01-01" }, { habit: "x", date: "2026-01-02" }, { habit: "x", date: "2026-01-02" }] };
  eq(await go(d), { data: { version: 4, habits: { x: H("走る", 0) }, records: { "2026-01-02": { x: 3 }, "2026-01-01": { x: 1 } } }, warnings: [] });
});
check("版2の悪い記録", async () => {
  const d = { version: 2, habits: [{ id: "h1", name: "a" }], records: [null, { habit: "h9", date: "2026-01-01" }, { habit: "h1", date: "2026-1-1" }, { habit: "h9", date: "2026-01-02" }, { habit: "h1", date: "2026-01-03" }] };
  const r = await go(d);
  eq(r.data.records, { "2026-01-03": { h1: 1 } });
  eq(r.warnings, [W(2, "W_BAD_ENTRY", 0), W(2, "W_UNKNOWN_HABIT", "h9"), W(2, "W_BAD_ENTRY", 2), W(2, "W_UNKNOWN_HABIT", "h9")]);
});
check("版3の目標", async () => {
  const r = await go(v3([h3("a", { type: "weekly", times: 3 }), h3("b", { type: "weekly", times: 0 }), h3("c", { type: "weekly", times: 9 }), h3("d", { type: "weekly", times: 2.5 }), h3("e", { type: "monthly" }), { id: "f", name: "f", archived: true }], []));
  eq(Object.values(r.data.habits).map((h) => h.target.times), [3, 1, 7, 7, 7, 7]);
  eq(r.warnings, ["b", "c", "d", "e", "f"].map((id) => W(3, "W_TARGET", id)));
});
check("archived と order", async () => {
  const r = await go(v3([h3("b", { type: "daily" }, { archived: true }), h3("a", { type: "daily" }, { archived: "true" })], []));
  eq(r.data.habits, { b: { ...H("b", 0), archived: true }, a: H("a", 1) });
});
check("版3の悪い記録と足し算", async () => {
  const rec = (habitId, date, count) => ({ habitId, date, count });
  const r = await go(v3([h3("a")], [rec("a", "2026-01-01", 2), rec("a", "2026-01-01", 3), rec("z", "2026-02-30", 0), rec("z", "2026-01-02", 0), rec("a", "2026-01-03", 0), rec("a", "2026-01-04", 1.5), rec("a", "2026-01-05", "1"), rec("toString", "2026-01-06", 1)]));
  eq(r.data.records, { "2026-01-01": { a: 5 } });
  eq(r.warnings, [W(3, "W_BAD_ENTRY", 2), W(3, "W_UNKNOWN_HABIT", "z"), W(3, "W_BAD_COUNT", 4), W(3, "W_BAD_COUNT", 5), W(3, "W_BAD_COUNT", 6), W(3, "W_UNKNOWN_HABIT", "toString")]);
});
check("ほかの項目を残す", async () => {
  const r = await go({ habits: [], log: {}, theme: "dark", user: { n: 1 } });
  eq(r.data, { version: 4, habits: {}, records: {}, theme: "dark", user: { n: 1 } });
  eq((await go({ version: 2, habits: [], records: [], memo: null })).data, { version: 4, habits: {}, records: {}, memo: null });
});
check("版4はそのまま", async () => {
  const d = { version: 4, habits: { h1: { name: " a ", archived: "x", target: {}, order: 9 } }, records: { bad: { h9: 0 } }, extra: 1 };
  eq(await go(d), { data: d, warnings: [] });
});
check("読めないデータ", () => errors([["", "E_PARSE"], ["{", "E_PARSE"], ["null", "E_SHAPE"], ["[]", "E_SHAPE"], ['"x"', "E_SHAPE"]]));
check("版の誤り", () => errors([['{"version":1,"habits":[],"log":{}}', "E_VERSION"], ['{"version":"2","habits":[],"records":[]}', "E_VERSION"], ['{"version":2.5}', "E_VERSION"], ['{"version":null}', "E_VERSION"], ['{"version":5}', "E_FUTURE"]]));
check("形の誤り", () => errors([["{}", "E_SHAPE"], ['{"habits":[],"log":[]}', "E_SHAPE"], ['{"habits":{},"log":{}}', "E_SHAPE"], ['{"version":2,"habits":[],"records":{}}', "E_SHAPE"], ['{"version":3,"records":[]}', "E_SHAPE"], ['{"version":4,"habits":[],"records":{}}', "E_SHAPE"]]));
check("10件を超える並びと段の順番", async () => {
  const names = Array.from({ length: 11 }, (_, i) => `n${i + 1}`);
  const r = await go({ habits: ["", ...names], log: { "2026-01-02": ["n10", "n2"], "2026-01-01": ["n11"] } });
  eq(Object.keys(r.data.records), ["2026-01-01", "2026-01-02"]);
  eq(r.data.habits.h11, H("n11", 10));
  eq(r.warnings, [W(1, "W_EMPTY_NAME", 0)]);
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
