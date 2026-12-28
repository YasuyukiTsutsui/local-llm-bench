import fs from "node:fs";
import assert from "node:assert/strict";
const _checks = [];
const check = (name, fn) => _checks.push([name, fn]);
const load = (p) => import("/w/" + p);
const eq = (got, want, label = "") => assert.deepStrictEqual(got, want, `${label} 期待 ${JSON.stringify(want)} / 実際 ${JSON.stringify(got)}`);

const r = async (t, d = {}, o) => (await load("template.mjs")).render(t, d, o);
async function table(rows) {
  for (const [t, d, want] of rows) eq(await r(t, d), want, JSON.stringify(t));
}
async function errors(rows) {
  const { render, TemplateError } = await load("template.mjs");
  for (const [t, code, line] of rows) {
    try {
      render(t, {});
    } catch (e) {
      assert.ok(e instanceof TemplateError, `${JSON.stringify(t)}: ${e}`);
      eq([e.code, e.line], [code, line], JSON.stringify(t));
      continue;
    }
    assert.fail(`${JSON.stringify(t)}: 誤りにならない`);
  }
}

check("置き換える文字と生の差し込み", () => table([
  ["{{ a }}|{{{a}}}", { a: `<b x="1">'&'</b>` }, `&lt;b x=&quot;1&quot;&gt;&#39;&amp;&#39;&lt;/b&gt;|<b x="1">'&'</b>`],
  ["{ {a} } {{ a }}", { a: "{{a}}" }, "{ {a} } {{a}}"],
]));
check("値の探し方", () => table([
  ["[{{a.b.c}}][{{x}}][{{n}}][{{z}}][{{f}}]", { a: { b: null }, n: null, z: 0, f: false }, "[][][][0][false]"],
  ["[{{constructor}}][{{a.toString}}][{{l.length}}][{{s.length}}]", { a: {}, l: [1, 2], s: "abc" }, "[][][2][3]"],
]));
check("真偽", () => table([
  ["{{#if a}}1{{else}}0{{/if}}{{#if b}}1{{else}}0{{/if}}{{#if c}}1{{else}}0{{/if}}{{#if d}}1{{else}}0{{/if}}{{#if e}}1{{else}}0{{/if}}", { a: [], b: {}, c: "0", d: 0, e: "" }, "01100"],
]));
check("else if の連なり", async () => {
  const t = "{{#if a}}A{{else if b}}B{{else if c}}C{{else}}D{{/if}}";
  await table([[t, { a: 1, b: 1 }, "A"], [t, { b: 1, c: 1 }, "B"], [t, { c: 1 }, "C"], [t, {}, "D"]]);
});
check("入れ子のブロック", () => table([
  ["{{#if a}}{{#if b}}1{{else}}2{{/if}}-{{#if c}}3{{/if}}{{else}}4{{/if}}", { a: 1, c: 1 }, "2-3"],
  ["{{#each rows}}[{{#each this}}{{this}}{{/each}}]{{/each}}", { rows: [[1, 2], [], [3]] }, "[12][][3]"],
]));
check("each の番号と端", () => table([
  ["{{#each xs}}{{@index}}{{this}}{{#if @first}}F{{/if}}{{#if @last}}L{{/if}},{{/each}}{{@index}}", { xs: ["a", "b", "c"] }, "0aF,1b,2cL,"],
]));
check("each のスコープ", () => table([
  ["{{#each items}}{{name}}:{{unit}}:{{this.name}};{{/each}}", { unit: "個", name: "外", items: [{ name: "a" }, { unit: "本" }] }, "a:個:a;外:本:;"],
  ["{{this.t}}{{#each l}}{{t}}{{/each}}", { t: "T", l: [{ t: null }] }, "T"],
  ["{{#each l}}{{o.x}};{{/each}}", { o: { x: "outer" }, l: [{ o: {} }, {}] }, ";outer;"],
]));
check("each の else", () => table([
  ["{{#each a}}x{{else}}なし{{n}}{{/each}}/{{#each b}}x{{else}}-{{/each}}/{{#each c}}x{{/each}}", { a: [], b: "abc", n: 1 }, "なし1/-/"],
]));
check("基本のフィルタ", () => table([
  ["{{ a | upper }} {{a|lower}} {{ n | upper }}[{{ z | upper }}]", { a: "aBc", n: 5, z: null }, "ABC abc 5[]"],
  ['{{a|default:"-"}}{{b|default:"-"}}{{c|default:"-"}}{{d|default:"-"}}{{e|default:"-"}}', { a: null, b: "", c: 0, d: false }, "--0false-"],
]));
check("truncate と join", () => table([
  ["{{ s | truncate:2 }}/{{ s | truncate : 3 }}/{{ t|truncate:0 }}", { s: "𠮷野家", t: "ab" }, "𠮷野…/𠮷野家/…"],
  ['{{ l | join }}/{{ l | join:"|" }}/{{ s | join:":" }}', { l: ["a", null, 2], s: "x" }, "a, , 2/a||2/x"],
]));
check("フィルタの順と引用符", () => table([
  ['{{ x | default:"a|b:c" | upper }}', {}, "A|B:C"],
  ['{{#each l}}{{this}}{{/each}}{{#if l | join:""}}y{{else}}n{{/if}}', { l: [""] }, "n"],
  ['{{ x | default:"<i>" }}{{{ x | default:"<i>" }}}', {}, "&lt;i&gt;<i>"],
]));
check("独自のフィルタ", async () => {
  const filters = { pad: (v, n) => String(v).padStart(n, "0"), upper: (v, a) => `${v}!${a}` };
  eq(await r('{{ n | pad:3 }} {{ n | upper }} {{ n | upper:"q" }}', { n: 7 }, { filters }), "007 7!undefined 7!q");
});
check("コメントと行の整理", () => table([
  ["a\n  {{#if x}}  \nb\n\t{{else}}\nc\n  {{/if}}\nd\n", { x: 1 }, "a\nb\nd\n"],
  ["a\r\n{{! メモ }}\r\nb\r\n", {}, "a\r\nb\r\n"],
  ["a\n{{!\n 2行 \n}}\nb", {}, "a\nb"],
]));
check("最後の行と消さない行", () => table([
  ["{{#if x}}\nb\n  {{/if}}", { x: 1 }, "b\n"],
  ["a\n  {{ x }}\nb\n", {}, "a\n  \nb\n"],
  ["a {{#if x}}\nb{{/if}}\n", { x: 1 }, "a \nb\n"],
  ["{{#if x}}{{/if}}\nz", {}, "\nz"],
  ["  {{! c }}\nz", {}, "z"],
]));
check("閉じ忘れと食い違い", () => errors([
  ["a\n{{ x", "E_UNCLOSED_TAG", 2],
  ["{{{ x }}", "E_UNCLOSED_TAG", 1],
  ["{{#if a}}\n{{#each b}}\n{{/if}}", "E_MISMATCH", 3],
  ["\n\n{{/each}}", "E_MISMATCH", 3],
  ["{{#if a}}\n{{#each b}}\n\n", "E_UNCLOSED_BLOCK", 2],
]));
check("構文の誤り", () => errors([
  ["{{  }}", "E_SYNTAX", 1],
  ["\n{{ a b }}", "E_SYNTAX", 2],
  ["{{#with a}}{{/with}}", "E_SYNTAX", 1],
  ["{{else}}", "E_SYNTAX", 1],
  ["{{#if a}}\n{{else}}\n{{else}}\n{{/if}}", "E_SYNTAX", 3],
  ["{{#if a}}{{else}}\n{{else if b}}{{/if}}", "E_SYNTAX", 2],
  ["{{#each a}}{{else if b}}{{/each}}", "E_SYNTAX", 1],
]));
check("フィルタの誤りと順番", () => errors([
  ["{{#if nothing}}\n{{ a | nope }}\n{{/if}}", "E_FILTER", 2],
  ["{{#if a}}\n{{ a | nope }}", "E_FILTER", 2],
  ["{{ }}\n{{ a | nope }}", "E_SYNTAX", 1],
  ["{{! a\nb\n}}\n{{ }}", "E_SYNTAX", 4],
]));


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
