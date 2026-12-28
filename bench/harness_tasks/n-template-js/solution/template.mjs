export class TemplateError extends Error {
  constructor(code, line) {
    super(`${code} (line ${line})`);
    this.name = "TemplateError";
    this.code = code;
    this.line = line;
  }
}

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const str = (v) => (v === undefined || v === null ? "" : String(v));
const truthy = (v) => (Array.isArray(v) ? v.length > 0 : Boolean(v));

const BUILTIN = {
  upper: (v) => str(v).toUpperCase(),
  lower: (v) => str(v).toLowerCase(),
  default: (v, a) => (v === undefined || v === null || v === "" ? a : v),
  truncate: (v, n) => {
    const c = [...str(v)];
    return c.length > n ? c.slice(0, n).join("") + "…" : str(v);
  },
  join: (v, sep = ", ") => (Array.isArray(v) ? v.map(str).join(sep) : v),
};

const NAME = "[A-Za-z_]\\w*";
const PATH = new RegExp(`^\\s*(@index|@first|@last|${NAME}(?:\\.${NAME})*)\\s*`);
const FILTER = new RegExp(`^\\|\\s*(${NAME})\\s*(?::\\s*(?:"([^"]*)"|(-?\\d+))\\s*)?`);

function parseExpr(src, line, filters) {
  const m = PATH.exec(src);
  if (!m) throw new TemplateError("E_SYNTAX", line);
  let rest = src.slice(m[0].length);
  const list = [];
  while (rest) {
    const f = FILTER.exec(rest);
    if (!f) throw new TemplateError("E_SYNTAX", line);
    const fn = Object.hasOwn(filters, f[1]) ? filters[f[1]] : Object.hasOwn(BUILTIN, f[1]) ? BUILTIN[f[1]] : null;
    if (!fn) throw new TemplateError("E_FILTER", line);
    list.push([fn, f[2] ?? (f[3] === undefined ? undefined : Number(f[3]))]);
    rest = rest.slice(f[0].length);
  }
  return { path: m[1].split("."), filters: list };
}

function scan(template) {
  const tokens = [];
  let pos = 0;
  let line = 1;
  const count = (s) => s.split("\n").length - 1;
  while (pos < template.length) {
    const open = template.indexOf("{{", pos);
    if (open < 0) break;
    const text = template.slice(pos, open);
    line += count(text);
    tokens.push({ type: "text", text });
    const raw = template[open + 2] === "{";
    const closer = raw ? "}}}" : "}}";
    const end = template.indexOf(closer, open + (raw ? 3 : 2));
    if (end < 0) {
      tokens.push({ type: "bad", line });
      return tokens;
    }
    const inner = template.slice(open + (raw ? 3 : 2), end);
    tokens.push({ type: raw ? "raw" : "tag", inner: inner.trim(), line });
    line += count(inner);
    pos = end + closer.length;
  }
  tokens.push({ type: "text", text: template.slice(pos) });
  return tokens;
}

const isControl = (t) => t.type === "tag" && (/^[#/!]/.test(t.inner) || /^else(\s|$)/.test(t.inner));

function trimLines(tokens) {
  const cut = [];
  tokens.forEach((t, i) => {
    if (!isControl(t)) return;
    const before = tokens[i - 1].text;
    const after = tokens[i + 1]?.text;
    if (after === undefined) return;
    const nl = before.lastIndexOf("\n");
    const head = before.slice(nl + 1);
    const atStart = nl >= 0 || i === 1;
    const tail = /^[ \t]*(\r?\n|$)/.exec(after);
    const isLast = i + 1 === tokens.length - 1;
    if (!atStart || !/^[ \t]*$/.test(head) || !tail || (!tail[1] && !isLast)) return;
    cut.push([i, head.length, tail[0].length]);
  });
  const starts = tokens.map(() => 0);
  const ends = tokens.map(() => 0);
  for (const [i, head, tail] of cut) {
    ends[i - 1] = head;
    starts[i + 1] = tail;
  }
  tokens.forEach((t, i) => {
    if (t.type === "text") t.text = t.text.slice(starts[i], t.text.length - ends[i]);
  });
}

function parse(template, filters) {
  const tokens = scan(template);
  trimLines(tokens);
  const root = [];
  const stack = [];
  let body = root;
  for (const t of tokens) {
    if (t.type === "text") {
      body.push(t.text);
      continue;
    }
    if (t.type === "bad") throw new TemplateError("E_UNCLOSED_TAG", t.line);
    const s = t.inner;
    const fail = (code = "E_SYNTAX") => {
      throw new TemplateError(code, t.line);
    };
    if (t.type === "raw") {
      body.push({ value: parseExpr(s, t.line, filters), raw: true });
      continue;
    }
    if (s.startsWith("!")) continue;
    let m;
    if (s.startsWith("#")) {
      m = /^#(if|each)\s+([\s\S]+)$/.exec(s);
      if (!m) fail();
      const node = { kind: m[1], branches: [[parseExpr(m[2], t.line, filters), []]], other: null };
      body.push(node);
      stack.push({ node, parent: body, line: t.line });
      body = node.branches[0][1];
    } else if (/^else(\s|$)/.test(s)) {
      const top = stack.at(-1);
      if (!top || top.node.other) fail();
      if (s === "else") {
        body = top.node.other = [];
      } else {
        m = /^else\s+if\s+([\s\S]+)$/.exec(s);
        if (!m || top.node.kind !== "if") fail();
        body = [];
        top.node.branches.push([parseExpr(m[1], t.line, filters), body]);
      }
    } else if (s.startsWith("/")) {
      const top = stack.at(-1);
      if (!top || s.slice(1).trim() !== top.node.kind) fail("E_MISMATCH");
      body = stack.pop().parent;
    } else {
      body.push({ value: parseExpr(s, t.line, filters), raw: false });
    }
  }
  if (stack.length) throw new TemplateError("E_UNCLOSED_BLOCK", stack.at(-1).line);
  return root;
}

const has = (v, k) => v !== null && v !== undefined && Object.hasOwn(Object(v), k);

function evaluate(expr, scopes) {
  const [first, ...rest] = expr.path;
  const top = scopes.at(-1);
  let v;
  if (first === "this") v = top.value;
  else if (first.startsWith("@")) v = top.meta?.[first];
  else v = scopes.findLast((s) => has(s.value, first))?.value[first];
  for (const key of rest) v = has(v, key) ? v[key] : undefined;
  for (const [fn, arg] of expr.filters) v = fn(v, arg);
  return v;
}

function run(nodes, scopes) {
  let out = "";
  for (const n of nodes) {
    if (typeof n === "string") out += n;
    else if (n.value) {
      const s = str(evaluate(n.value, scopes));
      out += n.raw ? s : s.replace(/[&<>"']/g, (c) => ESCAPES[c]);
    } else if (n.kind === "if") {
      const hit = n.branches.find(([e]) => truthy(evaluate(e, scopes)));
      out += run(hit ? hit[1] : (n.other ?? []), scopes);
    } else {
      const list = evaluate(n.branches[0][0], scopes);
      if (!Array.isArray(list) || !list.length) out += run(n.other ?? [], scopes);
      else
        list.forEach((value, i) => {
          out += run(n.branches[0][1], [...scopes, { value, meta: { "@index": i, "@first": i === 0, "@last": i === list.length - 1 } }]);
        });
    }
  }
  return out;
}

export function render(template, data, options = {}) {
  return run(parse(template, options.filters ?? {}), [{ value: data }]);
}
