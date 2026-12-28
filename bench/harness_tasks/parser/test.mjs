import fs from "node:fs";
import assert from "node:assert/strict";
const _checks = [];
const check = (name, fn) => _checks.push([name, fn]);
const load = (p) => import("/w/" + p);
const eq = (got, want, label = "") => assert.deepStrictEqual(got, want, `${label} 期待 ${JSON.stringify(want)} / 実際 ${JSON.stringify(got)}`);

const ev = async (src) => (await load("conf.js")).evaluate(src);
const x = async (expr) => (await ev(`x = ${expr};`)).x;
async function table(rows) {
  for (const [src, want] of rows) eq(await x(src), want, src);
}
async function errors(rows) {
  const { evaluate, ConfError } = await load("conf.js");
  for (const [src, code, line, column] of rows) {
    try {
      evaluate(src);
    } catch (e) {
      assert.ok(e instanceof ConfError, `${JSON.stringify(src)}: ${e}`);
      eq([e.code, e.line, e.column], [code, line, column], JSON.stringify(src));
      continue;
    }
    assert.fail(`${JSON.stringify(src)}: 誤りにならない`);
  }
}

check("四則と括弧", () => table([["1 + 2 * 3", 7], ["(1 + 2) * 3", 9], ["10 - 4 - 3", 3], ["20 / 2 / 5", 2], ["7 % 4 * 2", 6], ["1.5 * 4", 6]]));
check("べき乗と前置", () => table([["-2 ^ 2", -4], ["2 ^ 3 ^ 2", 512], ["2 ^ -1", 0.5], ["(-2) ^ 2", 4], ["- - 3", 3], ["2 * -3", -6], ["!false && false", false], ["-[1, 2][1] ^ 2", -4]]));
check("比較と論理の順", () => table([["1 + 1 == 2 && 3 > 2", true], ["false && false || true", true], ["true || false && false", true], ["(1 < 2) == true", true], ['"abc" < "abd"', true], ["2 >= 3", false]]));
check("三項演算子", () => table([["true ? 1 : false ? 2 : 3", 1], ["false ? 1 : false ? 2 : 3", 3], ["true ? false ? 1 : 2 : 3", 2], ["false || true ? 1 + 1 : 0", 2]]));
check("短絡と選ばない側", () => table([["false && nothing", false], ["true || 1 / 0 == 1", true], ["true ? 1 : nothing", 1], ["false ? 1 / 0 : 2", 2]]));
check("文字列と注釈", async () => {
  eq(await x('"a\\n\\t\\"\\\\#/*"'), 'a\n\t"\\#/*');
  eq(await ev('# c\nx = 1; /* a /* b */ c */ y = x; # z = ;\r\n'), { x: 1, y: 1 });
});
check("リストと添字", () => table([["[]", []], ["[1, [2, 3],]", [1, [2, 3]]], ["[1] + [2]", [1, 2]], ["[1,2,3][-1]", 3], ["[[1,2],[3]][0][1]", 2], ['"a𠮷b"[1]', "𠮷"], ['"abc"[-3]', "a"]]));
check("等しさ", async () => {
  await table([['1 == "1"', false], ["null == false", false], ["[1,[2]] == [1,[2]]", true], ["[1] != [1, 2]", true], ["null == null", true]]);
  eq((await ev("a { x = 1; y = 2; } b { y = 2; x = 1; } s = a == b;")).s, true);
});
check("ブロックと参照", async () => {
  const r = await ev('server { port = 8000 + 80; tls { on = port > 80; } empty {} }\nu = server.port * 2; v = server.tls.on;');
  eq(r, { server: { port: 8080, tls: { on: true }, empty: {} }, u: 16160, v: true });
  eq(Object.keys(r.server), ["port", "tls", "empty"]);
});
check("内側と外側の名前", async () => {
  eq(await ev("a = 1; b { c = a; a = 2; d = a; } e = a;"), { a: 1, b: { c: 1, a: 2, d: 2 }, e: 1 });
  eq(await ev("n = 5; o { n = n + 1; o = 3; p = o; }"), { n: 5, o: { n: 6, o: 3, p: 3 } });
});
check("定義前と閉じる前は見えない", () => errors([["a = a;", "E_NAME", 1, 5], ["x = y; y = 1;", "E_NAME", 1, 5], ["b {\n  c = b;\n}", "E_NAME", 2, 7], ["b { c = 1; } d = c;", "E_NAME", 1, 18], ["b { c = 1; } d = b.z;", "E_NAME", 1, 20]]));
check("二重の定義", () => errors([["a = 1;\na = 2;", "E_DUPLICATE", 2, 1], ["a = 1; a {}", "E_DUPLICATE", 1, 8], ["b { a {} a = 1; }", "E_DUPLICATE", 1, 10]]));
check("型の誤り", () => errors([['x = 1 + "a";', "E_TYPE", 1, 7], ["x = 1 && true;", "E_TYPE", 1, 7], ["x = true && 1;", "E_TYPE", 1, 10], ["x = !0;", "E_TYPE", 1, 5], ['x = -"a";', "E_TYPE", 1, 5], ["x = 1 ? 2 : 3;", "E_TYPE", 1, 7], ["x = [1][0.5];", "E_TYPE", 1, 8], ["x = 5[0];", "E_TYPE", 1, 6], ["x = [1].a;", "E_TYPE", 1, 8], ["x = null < 1;", "E_TYPE", 1, 10], ['x = [1]["0"];', "E_TYPE", 1, 8]]));
check("0除算と範囲外", () => errors([["x = 1 / 0;", "E_ZERO", 1, 7], ["x = 1 +\n 5 % (2 - 2);", "E_ZERO", 2, 4], ["x = [1][1];", "E_RANGE", 1, 8], ["x = [1][-2];", "E_RANGE", 1, 8], ['x = ""[0];', "E_RANGE", 1, 7]]));
check("構文の誤りの位置", () => errors([["x = 1 < 2 < 3;", "E_SYNTAX", 1, 11], ["x = 1 == 2 != 3;", "E_SYNTAX", 1, 12], ["x = 1", "E_SYNTAX", 1, 6], ["x = 1;\ny = (2;", "E_SYNTAX", 2, 7], ["a { x = 1;\n", "E_SYNTAX", 2, 1], ["x = [1,,2];", "E_SYNTAX", 1, 8], ["a {};", "E_SYNTAX", 1, 5], ["true = 1;", "E_SYNTAX", 1, 1], ["x = a.true;", "E_SYNTAX", 1, 7], ["x = .5;", "E_SYNTAX", 1, 5], ["x = 1.;", "E_SYNTAX", 1, 7]]));
check("字句の誤り", () => errors([["x = 1 & 2;", "E_CHAR", 1, 7], ["x = 1;\n  @", "E_CHAR", 2, 3], ['x = "ab', "E_STRING", 1, 5], ['x = "a\nb";', "E_STRING", 1, 5], ['x = "a\\q";', "E_STRING", 1, 7], ["x = 1; /* a /* b */", "E_COMMENT", 1, 8]]));
check("列はコードポイントとタブ1", () => errors([['\tx = "𠮷" - 1;', "E_TYPE", 1, 10], ["/* あ\n𠮷 */ x = y;", "E_NAME", 2, 10]]));
check("誤りの優先順", () => errors([["x = y;\nz = ;", "E_SYNTAX", 2, 5], ["x = ;\n$", "E_CHAR", 2, 1], ['x = 1 / 0; y = "', "E_STRING", 1, 16], ["x = 1 / 0; y = z;", "E_ZERO", 1, 7]]));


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
