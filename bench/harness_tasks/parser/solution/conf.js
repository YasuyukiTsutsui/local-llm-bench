export class ConfError extends Error {
  constructor(code, line, column) {
    super(`${code} (${line}:${column})`);
    this.name = "ConfError";
    this.code = code;
    this.line = line;
    this.column = column;
  }
}

const fail = (code, at) => { throw new ConfError(code, at.line, at.column); };
const SYMBOLS = ["&&", "||", "==", "!=", "<=", ">=", ..."=;{}()[],.?:+-*/%^!<>"];

function lex(source) {
  const s = [...source];
  const tokens = [];
  let i = 0, line = 1, column = 1;
  const here = () => ({ line, column });
  const step = () => {
    if (s[i] === "\n") { line++; column = 1; } else column++;
    return s[i++];
  };
  while (i < s.length) {
    const c = s[i];
    const at = here();
    if (" \t\r\n".includes(c)) step();
    else if (c === "#") while (i < s.length && s[i] !== "\n") step();
    else if (c === "/" && s[i + 1] === "*") {
      let depth = 0;
      do {
        if (i >= s.length) fail("E_COMMENT", at);
        if (s[i] === "/" && s[i + 1] === "*") { depth++; step(); step(); }
        else if (s[i] === "*" && s[i + 1] === "/") { depth--; step(); step(); }
        else step();
      } while (depth > 0);
    } else if (c === '"') {
      step();
      let value = "";
      for (;;) {
        if (i >= s.length || s[i] === "\n") fail("E_STRING", at);
        if (s[i] === '"') break;
        if (s[i] === "\\") {
          const slash = here();
          step();
          if (i >= s.length || s[i] === "\n") fail("E_STRING", at);
          const escaped = { n: "\n", t: "\t", '"': '"', "\\": "\\" }[s[i]];
          if (escaped === undefined) fail("E_STRING", slash);
          value += escaped;
          step();
        } else value += step();
      }
      step();
      tokens.push({ type: "string", value, ...at });
    } else if (/[0-9]/.test(c)) {
      let text = "";
      while (/[0-9]/.test(s[i] ?? "")) text += step();
      if (s[i] === "." && /[0-9]/.test(s[i + 1] ?? "")) {
        text += step();
        while (/[0-9]/.test(s[i] ?? "")) text += step();
      }
      tokens.push({ type: "number", value: Number(text), ...at });
    } else if (/[A-Za-z_]/.test(c)) {
      let text = "";
      while (/[A-Za-z0-9_]/.test(s[i] ?? "")) text += step();
      const type = ["true", "false", "null"].includes(text) ? "word" : "name";
      tokens.push({ type, value: text, ...at });
    } else {
      const symbol = SYMBOLS.find((x) => c + (s[i + 1] ?? "") === x) ?? (SYMBOLS.includes(c) ? c : null);
      if (!symbol) fail("E_CHAR", at);
      for (let k = 0; k < symbol.length; k++) step();
      tokens.push({ type: "symbol", value: symbol, ...at });
    }
  }
  tokens.push({ type: "end", ...here() });
  return tokens;
}

function parse(tokens) {
  let pos = 0;
  const peek = () => tokens[pos];
  const is = (v) => peek().type === "symbol" && peek().value === v;
  const eat = (v) => (is(v) ? tokens[pos++] : null);
  const need = (v) => eat(v) ?? fail("E_SYNTAX", peek());
  const name = () => (peek().type === "name" ? tokens[pos++] : fail("E_SYNTAX", peek()));
  const expr = () => {
    const cond = level(0);
    const at = eat("?");
    if (!at) return cond;
    const a = expr();
    need(":");
    return { k: "if", cond, a, b: expr(), at };
  };
  const LEVELS = [["||"], ["&&"], ["==", "!=", "<", "<=", ">", ">="], ["+", "-"], ["*", "/", "%"]];
  const level = (n) => {
    if (n === LEVELS.length) return unary();
    let left = level(n + 1);
    while (peek().type === "symbol" && LEVELS[n].includes(peek().value)) {
      const at = tokens[pos++];
      left = { k: "bin", op: at.value, left, right: level(n + 1), at };
      if (n === 2) {
        if (peek().type === "symbol" && LEVELS[n].includes(peek().value)) fail("E_SYNTAX", peek());
        break;
      }
    }
    return left;
  };
  const unary = () => {
    const at = eat("-") ?? eat("!");
    if (at) return { k: "un", op: at.value, value: unary(), at };
    const base = postfix();
    const hat = eat("^");
    return hat ? { k: "bin", op: "^", left: base, right: unary(), at: hat } : base;
  };
  const postfix = () => {
    let node = primary();
    for (;;) {
      let at;
      if ((at = eat("."))) node = { k: "dot", node, name: name(), at };
      else if ((at = eat("["))) {
        node = { k: "index", node, index: expr(), at };
        need("]");
      } else return node;
    }
  };
  const primary = () => {
    const t = peek();
    if (t.type === "number" || t.type === "string") return pos++, { k: "lit", value: t.value };
    if (t.type === "word") return pos++, { k: "lit", value: JSON.parse(t.value) };
    if (t.type === "name") return pos++, { k: "ref", token: t };
    if (eat("(")) {
      const inner = expr();
      need(")");
      return inner;
    }
    if (eat("[")) {
      const items = [];
      while (!eat("]")) {
        items.push(expr());
        if (!eat(",")) { need("]"); break; }
      }
      return { k: "list", items };
    }
    return fail("E_SYNTAX", t);
  };
  const statement = () => {
    const token = name();
    if (eat("{")) {
      const body = [];
      while (!eat("}")) body.push(statement());
      return { token, body };
    }
    need("=");
    const value = expr();
    need(";");
    return { token, value };
  };
  const program = [];
  while (peek().type !== "end") program.push(statement());
  return program;
}

const typeOf = (v) => (v === null ? "null" : Array.isArray(v) ? "list" : typeof v === "object" ? "block" : typeof v);
function same(a, b) {
  if (typeOf(a) !== typeOf(b)) return false;
  if (a === null || typeof a !== "object") return a === b;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((k) => Object.hasOwn(b, k) && same(a[k], b[k]));
}

function run(node, scopes) {
  const go = (n) => run(n, scopes);
  const want = (value, type, at) => (typeOf(value) === type ? value : fail("E_TYPE", at));
  switch (node.k) {
    case "lit": return node.value;
    case "list": return node.items.map(go);
    case "ref": {
      const scope = scopes.findLast((s) => Object.hasOwn(s, node.token.value));
      return scope ? scope[node.token.value] : fail("E_NAME", node.token);
    }
    case "if": return want(go(node.cond), "boolean", node.at) ? go(node.a) : go(node.b);
    case "un": {
      const v = go(node.value);
      return node.op === "-" ? -want(v, "number", node.at) : !want(v, "boolean", node.at);
    }
    case "dot": {
      const v = want(go(node.node), "block", node.at);
      return Object.hasOwn(v, node.name.value) ? v[node.name.value] : fail("E_NAME", node.name);
    }
    case "index": {
      let v = go(node.node);
      if (typeof v === "string") v = [...v];
      want(v, "list", node.at);
      const i = go(node.index);
      if (!Number.isInteger(i)) fail("E_TYPE", node.at);
      if (i >= v.length || i < -v.length) fail("E_RANGE", node.at);
      return v.at(i);
    }
    default: {
      const { op, at } = node;
      const a = go(node.left);
      if (op === "&&" || op === "||") {
        if (want(a, "boolean", at) === (op === "||")) return a;
        return want(go(node.right), "boolean", at);
      }
      const b = go(node.right);
      if (op === "==") return same(a, b);
      if (op === "!=") return !same(a, b);
      const type = typeOf(a);
      const allowed = op === "+" ? ["number", "string", "list"] : ["<", "<=", ">", ">="].includes(op) ? ["number", "string"] : ["number"];
      if (type !== typeOf(b) || !allowed.includes(type)) fail("E_TYPE", at);
      if ((op === "/" || op === "%") && b === 0) fail("E_ZERO", at);
      switch (op) {
        case "+": return type === "list" ? [...a, ...b] : a + b;
        case "-": return a - b;
        case "*": return a * b;
        case "/": return a / b;
        case "%": return a % b;
        case "^": return a ** b;
        case "<": return a < b;
        case "<=": return a <= b;
        case ">": return a > b;
        default: return a >= b;
      }
    }
  }
}

export function evaluate(source) {
  const program = parse(lex(source));
  const exec = (statements, scopes) => {
    const block = scopes.at(-1);
    for (const s of statements) {
      if (Object.hasOwn(block, s.token.value)) fail("E_DUPLICATE", s.token);
      if (s.body) {
        const inner = {};
        exec(s.body, [...scopes, inner]);
        block[s.token.value] = inner;
      } else block[s.token.value] = run(s.value, scopes);
    }
    return block;
  };
  return exec(program, [{}]);
}
