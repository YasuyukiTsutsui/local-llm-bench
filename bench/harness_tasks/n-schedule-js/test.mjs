import fs from "node:fs";
import assert from "node:assert/strict";
const _checks = [];
const check = (name, fn) => _checks.push([name, fn]);
const load = (p) => import("/w/" + p);
const eq = (got, want, label = "") => assert.deepStrictEqual(got, want, `${label} 期待 ${JSON.stringify(want)} / 実際 ${JSON.stringify(got)}`);

const M = () => load("schedule.mjs");
const ev = (more = {}) => ({ id: "a", title: "会", date: "2026-03-02", time: "09:00", duration: 30, ...more });
const dates = async (more, from = "2026-01-01", to = "2026-12-31") => (await M()).expand([ev(more)], from, to).map((o) => o.date.slice(5));

check("単発の形と範囲", async () => {
  const { expand } = await M();
  eq(expand([ev()], "2026-03-02", "2026-03-02"), [{ id: "a", originalDate: "2026-03-02", date: "2026-03-02", time: "09:00", duration: 30, title: "会" }]);
  eq(expand([ev()], "2026-03-03", "2026-03-09"), []);
});
check("毎日と間隔と count", async () => {
  eq(await dates({ repeat: { freq: "daily", interval: 10, count: 4 } }), ["03-02", "03-12", "03-22", "04-01"]);
  eq(await dates({ repeat: { freq: "daily", count: 5 } }, "2026-03-05", "2026-03-31"), ["03-05", "03-06"]);
});
check("until は当日を含む", async () => {
  eq(await dates({ repeat: { freq: "daily", interval: 2, until: "2026-03-06" } }), ["03-02", "03-04", "03-06"]);
});
check("毎週の曜日と起点より前", async () => {
  eq(await dates({ date: "2026-03-04", repeat: { freq: "weekly", days: ["FR", "MO", "MO"], count: 4 } }), ["03-06", "03-09", "03-13", "03-16"]);
  eq(await dates({ date: "2026-03-05", repeat: { freq: "weekly", count: 3 } }), ["03-05", "03-12", "03-19"]);
});
check("隔週は月曜始まりの週で数える", async () => {
  eq(await dates({ date: "2026-03-08", repeat: { freq: "weekly", interval: 2, days: ["SU", "MO"], count: 5 } }), ["03-08", "03-16", "03-22", "03-30", "04-05"]);
});
check("毎月のない日は飛ばす", async () => {
  eq(await dates({ date: "2026-01-31", repeat: { freq: "monthly", count: 4 } }), ["01-31", "03-31", "05-31", "07-31"]);
  eq(await dates({ date: "2026-01-29", repeat: { freq: "monthly", interval: 1, until: "2026-04-29" } }), ["01-29", "03-29", "04-29"]);
});
check("例外は count に数える", async () => {
  eq(await dates({ repeat: { freq: "daily", count: 4 }, exceptions: ["2026-03-03", "2027-01-01"] }), ["03-02", "03-04", "03-05"]);
});
check("変更は書いた項目だけ", async () => {
  const { expand } = await M();
  const e = ev({ repeat: { freq: "daily", count: 3 }, overrides: { "2026-03-03": { time: "14:00", title: "別" }, "2026-03-04": { duration: 90 }, "2026-05-01": { title: "x" } } });
  eq(expand([e], "2026-03-01", "2026-05-31").map((o) => [o.originalDate.slice(5), o.date.slice(5), o.time, o.duration, o.title]), [
    ["03-02", "03-02", "09:00", 30, "会"],
    ["03-03", "03-03", "14:00", 30, "別"],
    ["03-04", "03-04", "09:00", 90, "会"],
  ]);
});
check("取り消しと例外の優先", async () => {
  eq(await dates({ repeat: { freq: "daily", count: 4 }, exceptions: ["2026-03-04"], overrides: { "2026-03-03": { cancelled: true }, "2026-03-04": { date: "2026-03-20" } } }), ["03-02", "03-05"]);
});
check("範囲の外からの移動", async () => {
  const more = { repeat: { freq: "weekly" }, overrides: { "2026-04-06": { date: "2026-03-10" }, "2026-03-09": { date: "2026-05-01" }, "2026-03-02": { date: "2026-02-27" } } };
  eq(await dates(more, "2026-03-09", "2026-03-16"), ["03-10", "03-16"]);
  eq(await dates(more, "2026-02-01", "2026-02-28"), ["02-27"]);
});
check("終わった繰り返しの移動と until", async () => {
  eq(await dates({ repeat: { freq: "daily", until: "2026-03-03" }, overrides: { "2026-03-03": { date: "2026-03-30" }, "2026-03-04": { date: "2026-03-15" } } }), ["03-02", "03-30"]);
});
check("並び順", async () => {
  const { expand } = await M();
  const list = [ev({ id: "b" }), ev({ id: "a10" }), ev({ id: "a2" }), ev({ id: "Z" }), ev({ id: "c", time: "08:00" }), ev({ id: "d", date: "2026-03-01", time: "23:00" })];
  eq(expand(list, "2026-03-01", "2026-03-31").map((o) => o.id), ["d", "c", "Z", "a10", "a2", "b"]);
});
check("範囲の誤りと引数を変えない", async () => {
  const { expand } = await M();
  for (const [f, t] of [["2026-03-02", "2026-03-01"], ["2026-02-30", "2026-03-01"], ["2026-03-01", "x"]]) assert.throws(() => expand([ev()], f, t), RangeError);
  const e = ev({ repeat: { freq: "weekly", days: ["FR", "MO"], count: 3 }, overrides: { "2026-03-06": { time: "10:00" } } });
  const before = JSON.stringify(e);
  expand([e], "2026-03-01", "2026-03-31");
  eq(JSON.stringify(e), before);
});
check("重なりと接する回", async () => {
  const { conflicts } = await M();
  const list = [ev({ id: "a", duration: 60 }), ev({ id: "b", time: "10:00" }), ev({ id: "c", time: "09:30" }), ev({ id: "d", time: "09:59", duration: 5 })];
  eq(conflicts(list, "2026-03-01", "2026-03-31").map(([x, y]) => x.id + y.id), ["ac", "ad", "cd", "db"]);
});
check("日をまたぐ重なり", async () => {
  const { conflicts } = await M();
  const list = [ev({ id: "n", time: "23:00", duration: 120, repeat: { freq: "daily", count: 2 } }), ev({ id: "m", date: "2026-03-03", time: "00:30" })];
  eq(conflicts(list, "2026-03-01", "2026-03-31").map(([x, y]) => [x.id, x.date.slice(5), y.id, y.date.slice(5)]), [["n", "03-02", "m", "03-03"]]);
  eq(conflicts([ev({ id: "s", duration: 2000, repeat: { freq: "daily", count: 3 } })], "2026-03-01", "2026-03-31").length, 2);
});
check("予定の誤り", async () => {
  const { expand, ScheduleError } = await M();
  const rows = [
    [{ date: "2026-02-29" }, "E_DATE"], [{ exceptions: ["3/4"] }, "E_DATE"], [{ overrides: { "2026-03-02": { date: "2026-04-31" } } }, "E_DATE"],
    [{ time: "24:00" }, "E_TIME"], [{ overrides: { "2026-03-02": { time: "9:00" } } }, "E_TIME"],
    [{ duration: 0 }, "E_DURATION"], [{ overrides: { "2026-03-02": { duration: 1.5 } } }, "E_DURATION"],
    [{ repeat: { freq: "yearly" } }, "E_REPEAT"], [{ repeat: { freq: "daily", interval: 0 } }, "E_REPEAT"], [{ repeat: { freq: "daily", count: 1, until: "2026-04-01" } }, "E_REPEAT"],
    [{ repeat: { freq: "daily", days: ["MO"] } }, "E_REPEAT"], [{ repeat: { freq: "weekly", days: [] } }, "E_REPEAT"], [{ repeat: { freq: "weekly", days: ["Mon"] } }, "E_REPEAT"],
  ];
  for (const [more, code] of rows) {
    assert.throws(() => expand([ev({ id: "ok" }), ev(more)], "2030-01-01", "2030-01-02"), (e) => e instanceof ScheduleError && e.code === code, JSON.stringify(more));
  }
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
