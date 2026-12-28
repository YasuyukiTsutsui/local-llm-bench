import fs from "node:fs";
import assert from "node:assert/strict";
const _checks = [];
const check = (name, fn) => _checks.push([name, fn]);
const load = (p) => import("/w/" + p);
const eq = (got, want, label = "") => assert.deepStrictEqual(got, want, `${label} 期待 ${JSON.stringify(want)} / 実際 ${JSON.stringify(got)}`);

const CSV = "date,category,amount,memo\n2026-06-01,食費,1280,a\n2026-06-02,交通費,420,\n2026-06-05,食費,3400,b,c\n2026-06-10,日用品,980,\n2026-06-12,食費,-300,\n2026-05-30,食費,9999,\n";
async function go(args, config, extra = {}) {
  const { run } = await load("src/cli.js");
  const files = { "data/expenses.csv": CSV, ...extra };
  if (config !== undefined) files["kakeibo.config.json"] = typeof config === "string" ? config : JSON.stringify(config);
  let out = "", err = "";
  const io = {
    readFile: (p) => { if (Object.hasOwn(files, p)) return files[p]; throw Object.assign(new Error("no"), { code: "ENOENT" }); },
    stdout: (s) => (out += s), stderr: (s) => (err += s),
  };
  const code = run(["report", "--month", "2026-06", ...args], io);
  return { code, out, err };
}
const json = async (args, config, extra) => JSON.parse((await go(["--format", "json", ...args], config, extra)).out);
const failed = (r, code, name, label) => {
  eq([r.code, r.out], [code, ""], label);
  assert.match(r.err, new RegExp(`^error\\[${name}[A-Z_]*\\]: [^\\n]+\\n$`), label);
};
const PLAIN = "2026-06 の支出\n食費    ¥4,380\n日用品  ¥980\n交通費  ¥420\n合計    ¥5,780\n";
const cat = (r, name) => r.categories.find((c) => c.name === name);

check("予算なしの text は変わらない", async () => {
  eq((await go([])).out, PLAIN);
  eq((await go([], { budgets: {}, warnAt: 50 })).out, PLAIN);
});
check("予算なしの json は変わらない", async () => {
  eq(await json([]), { month: "2026-06", total: 5780, categories: [{ name: "食費", amount: 4380 }, { name: "日用品", amount: 980 }, { name: "交通費", amount: 420 }] });
});
check("設定の予算を text に出す", async () => {
  const r = await go([], { budgets: { 食費: 5000, 交通費: 400 } });
  eq([r.code, r.out], [0, "2026-06 の支出\n食費    ¥4,380  / ¥5,000  残り ¥620  [注意]\n日用品  ¥980\n交通費  ¥420  / ¥400  残り -¥20  [超過]\n合計    ¥5,780\n"]);
});
check("ok には印を付けない", async () => {
  eq((await go([], { budgets: { 日用品: 10000 } })).out.split("\n")[2], "日用品  ¥980  / ¥10,000  残り ¥9,020");
});
check("json の項目", async () => {
  const r = await json([], { budgets: { 食費: 5000, 交通費: 400 } });
  eq(cat(r, "食費"), { name: "食費", amount: 4380, budget: 5000, remaining: 620, status: "warn" });
  eq(cat(r, "日用品"), { name: "日用品", amount: 980 });
  eq([r.over_count, r.warn_count, r.total], [1, 1, 5780]);
});
check("支出のない予算も並べる", async () => {
  const r = await json(["--budget", "娯楽=3000", "--budget", "医療=0"]);
  eq(r.categories.map((c) => c.name), ["食費", "日用品", "交通費", "医療", "娯楽"]);
  eq(cat(r, "娯楽"), { name: "娯楽", amount: 0, budget: 3000, remaining: 3000, status: "ok" });
  eq(cat(r, "医療"), { name: "医療", amount: 0, budget: 0, remaining: 0, status: "ok" });
});
check("状態の境目", async () => {
  const s = async (budget, args = []) => cat(await json(["--budget", `交通費=${budget}`, ...args]), "交通費").status;
  eq([await s(420), await s(419), await s(525), await s(526), await s(0)], ["warn", "over", "warn", "ok", "over"]);
  eq([await s(600, ["--warn-at", "70"]), await s(600, ["--warn-at", "71"]), await s(421, ["--warn-at", "100"])], ["warn", "ok", "ok"]);
});
check("引数が設定より優先", async () => {
  const conf = { budgets: { 食費: 100, 日用品: 2000 }, warnAt: 1 };
  const r = await json(["--budget", "食費=1", "--budget", "食費=100000", "--warn-at", "100"], conf);
  eq([cat(r, "食費").budget, cat(r, "食費").status, cat(r, "日用品").budget, cat(r, "日用品").status], [100000, "ok", 2000, "ok"]);
});
check("設定の warnAt", async () => {
  eq(cat(await json([], { budgets: { 日用品: 2000 }, warnAt: 49 }), "日用品").status, "warn");
});
check("--budget の誤り", async () => {
  for (const v of ["食費", "=100", "食費=", "食費=-1", "食費=1.5", "食費=abc", "食費=1e3"]) failed(await go(["--budget", v]), 2, "E_USAGE", v);
  failed(await go(["--budget"]), 2, "E_USAGE", "値なし");
});
check("--warn-at の誤り", async () => {
  for (const v of ["0", "101", "80.5", "x", "-1"]) failed(await go(["--warn-at", v]), 2, "E_USAGE", v);
  failed(await go(["--warn-at", "--format", "json"]), 2, "E_USAGE", "値なし");
});
check("設定の budgets の誤り", async () => {
  for (const budgets of [[], 5, "x", null, { a: -1 }, { a: 1.5 }, { a: "100" }]) failed(await go([], { budgets }), 1, "E_CONFIG", JSON.stringify(budgets));
});
check("設定の warnAt の誤り", async () => {
  for (const warnAt of [0, 101, 50.5, "80", null]) failed(await go([], { warnAt }), 1, "E_CONFIG", JSON.stringify(warnAt));
});
check("--config と data の指定", async () => {
  const r = await go(["--config", "c.json", "--data", "d.csv"], undefined, { "c.json": '{"budgets":{"本":1000},"format":"json"}', "d.csv": "date,category,amount,memo\n2026-06-01,本,1500,\n" });
  const out = JSON.parse(r.out);
  eq([out.total, out.over_count, out.warn_count], [1500, 1, 0]);
});
check("これまでの誤りの扱い", async () => {
  failed(await go(["--config", "none.json"]), 1, "E_NO_FILE");
  failed(await go([], "{oops"), 1, "E_CONFIG");
  failed(await go(["--nope", "1"]), 2, "E_USAGE");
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
