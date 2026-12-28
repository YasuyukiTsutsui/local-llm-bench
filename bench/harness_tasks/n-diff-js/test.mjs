import fs from "node:fs";
import assert from "node:assert/strict";
const _checks = [];
const check = (name, fn) => _checks.push([name, fn]);
const load = (p) => import("/w/" + p);
const eq = (got, want, label = "") => assert.deepStrictEqual(got, want, `${label} 期待 ${JSON.stringify(want)} / 実際 ${JSON.stringify(got)}`);

const M = () => load("diff.mjs");
const J = (s) => JSON.parse(s);
const A = (path, value) => ({ op: "add", path, value });
const R = (path, old) => ({ op: "remove", path, old });
const P = (path, old, value) => ({ op: "replace", path, old, value });
async function throws(doc, ops, code, index) {
  const { apply, PatchError } = await M();
  assert.throws(() => apply(doc, ops), (e) => e instanceof PatchError && e.code === code && e.index === index, `${JSON.stringify(ops)} が ${code}(${index}) にならない`);
}
async function round(a, b) {
  const { diff, apply, invert } = await M();
  const ops = diff(a, b);
  eq(apply(a, ops), b, "apply");
  eq(apply(b, invert(ops)), a, "invert");
}

check("同じ値は空", async () => {
  const { diff } = await M();
  eq(diff({ a: [1, { b: null }], c: 1 }, { c: 1, a: [1, { b: null }] }), []);
  eq(diff(1, 1), []);
});
check("オブジェクトのキーの順", async () => {
  const { diff } = await M();
  eq(diff({ z: 1, b: 2, m: { y: 1 } }, { a: 0, m: { y: 2 }, z: 1 }), [A(["a"], 0), R(["b"], 2), P(["m", "y"], 1, 2)]);
});
check("配列が伸びる縮む", async () => {
  const { diff } = await M();
  eq(diff([1, 2], [1, 3, 4, 5]), [P([1], 2, 3), A([2], 4), A([3], 5)]);
  eq(diff({ l: [1, 2, 3, 4] }, { l: [9] }), [P(["l", 0], 1, 9), R(["l", 3], 4), R(["l", 2], 3), R(["l", 1], 2)]);
});
check("型が違えば replace", async () => {
  const { diff } = await M();
  eq(diff({ a: [], b: null, c: 1 }, { a: {}, b: {}, c: "1" }), [P(["a"], [], {}), P(["b"], null, {}), P(["c"], 1, "1")]);
  eq(diff([1], { 0: 1 }), [P([], [1], { 0: 1 })]);
});
check("値はコピー", async () => {
  const { diff, apply } = await M();
  const b = { x: { y: [1] } };
  const ops = diff({}, b);
  b.x.y.push(2);
  eq(ops[0].value, { y: [1] });
  const out = apply({}, ops);
  out.x.y.push(3);
  eq(ops[0].value, { y: [1] });
});
check("apply は引数を変えない", async () => {
  const { apply } = await M();
  const doc = { a: { b: [1, 2] } };
  const out = apply(doc, [A(["a", "b", 0], 0), P(["a", "b", 2], 2, 5)]);
  eq([out, doc], [{ a: { b: [0, 1, 5] } }, { a: { b: [1, 2] } }]);
  const same = apply(doc, []);
  same.a.b.push(9);
  eq(doc.a.b, [1, 2]);
  eq(apply(1, [P([], 1, [2])]), [2]);
});
check("往復", async () => {
  await round({ a: [1, [2, 3], { k: "v" }], b: true }, { a: [[2], 1], c: { d: null } });
  await round([1, 2, 3, 4, 5], []);
  await round([], [[], {}, null]);
  await round(null, { a: 1 });
});
check("打ち消しの形", async () => {
  const { invert } = await M();
  const ops = [A(["a"], 1), R([0], [2]), P(["b"], 3, 4)];
  const keep = JSON.stringify(ops);
  eq(invert(ops), [P(["b"], 4, 3), A([0], [2]), R(["a"], 1)]);
  eq(JSON.stringify(ops), keep);
});
check("特別な名前のキー", async () => {
  const { diff, apply } = await M();
  const a = J('{"__proto__": {"x": 1}, "constructor": 1}');
  const b = J('{"__proto__": {"x": 2}, "toString": 3}');
  const ops = diff(a, b);
  eq(ops.map((o) => [o.op, o.path.join(".")]), [["replace", "__proto__.x"], ["remove", "constructor"], ["add", "toString"]]);
  eq(apply(a, ops), b);
  eq(apply({}, [A(["__proto__"], 1)]), J('{"__proto__": 1}'));
  eq(diff({}, J('{"__proto__": 1}')).length, 1);
});
check("パスの誤り", async () => {
  await throws({ a: 1 }, [A(["a", "b"], 1)], "E_PATH", 0);
  await throws({}, [A(["x", "y"], 1)], "E_PATH", 0);
  await throws([1], [A([2], 1)], "E_PATH", 0);
  await throws([1], [R([1], 1)], "E_PATH", 0);
  await throws([1], [P(["0"], 1, 2)], "E_PATH", 0);
  await throws({ 0: 1 }, [P([0], 1, 2)], "E_PATH", 0);
  await throws([1], [A([-1], 1)], "E_PATH", 0);
  await throws({}, [A([], 1)], "E_PATH", 0);
  await throws({}, [R([], {})], "E_PATH", 0);
});
check("あるなしと値の食い違い", async () => {
  await throws({ a: 1 }, [A(["a"], 2)], "E_EXISTS", 0);
  await throws({ a: 1 }, [R(["b"], 1)], "E_MISSING", 0);
  await throws({ a: 1 }, [P(["toString"], 1, 2)], "E_MISSING", 0);
  await throws({ a: 1 }, [P(["a"], "1", 2)], "E_MISMATCH", 0);
  await throws({ a: [1] }, [R(["a"], [1, 2])], "E_MISMATCH", 0);
});
check("途中の失敗", async () => {
  const doc = { a: 1 };
  await throws(doc, [A(["b"], 2), P(["a"], 1, 3), R(["c"], 0)], "E_MISSING", 2);
  eq(doc, { a: 1 });
});
check("衝突: 同じ場所と親子", async () => {
  const { conflicts } = await M();
  eq(conflicts([P(["a"], 1, 2), R(["b"], { c: 1 }), A(["d", "e"], 1)], [P(["b", "c"], 1, 2), P(["a"], 1, 3), A(["d", "f"], 1), A(["dd"], 1)]), [{ a: 0, b: 1 }, { a: 1, b: 0 }]);
  eq(conflicts([P([], 1, 2)], [A(["x"], 1), R(["y"], 1)]), [{ a: 0, b: 0 }, { a: 0, b: 1 }]);
});
check("衝突: 同じ操作は除く", async () => {
  const { conflicts } = await M();
  eq(conflicts([P(["a"], 1, { x: 1, y: 2 })], [P(["a"], 1, { y: 2, x: 1 })]), []);
  eq(conflicts([R(["l", 0], 1)], [R(["l", 0], 1)]), []);
  eq(conflicts([A(["k"], 1)], [A(["k"], 2)]), [{ a: 0, b: 0 }]);
});
check("衝突: 配列の位置のずれ", async () => {
  const { conflicts } = await M();
  const base = [A(["l", 1], 9)];
  eq(conflicts(base, [P(["l", 0], 1, 2), P(["l", 3], 1, 2), P(["l", 2, "n"], 1, 2), P(["m", 3], 1, 2)]), [{ a: 0, b: 1 }, { a: 0, b: 2 }]);
  eq(conflicts([P(["l", 3], 1, 2), P(["l", 0], 1, 2)], [R(["l", 1], 0)]), [{ a: 0, b: 0 }]);
});
check("衝突: ずれない場合", async () => {
  const { conflicts } = await M();
  eq(conflicts([P([1], 1, 2)], [P([3], 1, 2)]), []);
  eq(conflicts([A(["o", "k"], 1)], [A(["o", "z"], 1)]), []);
  eq(conflicts([A(["l", 0], 1)], [P(["l", "5"], 1, 2)]), []);
  eq(conflicts([P([0], 1, 2)], [P(["0"], 1, 2)]), []);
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
