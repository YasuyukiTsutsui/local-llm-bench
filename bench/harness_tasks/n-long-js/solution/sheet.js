// 表計算シートの本体。画面の描画は持たない。
//
// セルの番地は "A1" の形(列は A〜Z、行は 1〜ROWS)。範囲は "A1:C3" の形。
// 中身を変える操作はすべて _mutate() を通す。_mutate() は読み取り専用の確認、undo の記録、
// 版番号の更新、計算結果の破棄、変更の通知をまとめて受け持つ。

export const COLS = 26;
export const ROWS = 1000;
export const DEFAULT_HEIGHT = 20;
export const DEFAULT_WIDTH = 80;

export class ReadOnlyError extends Error {
  constructor() {
    super("sheet is read-only");
    this.name = "ReadOnlyError";
  }
}

export class ProtectedError extends Error {
  constructor(where) {
    super(`protected: ${where}`);
    this.name = "ProtectedError";
  }
}

// ---- 番地 ---------------------------------------------------------------

export function colName(col) {
  return String.fromCharCode(64 + col);
}

export function parseAddress(address) {
  const m = /^\$?([A-Za-z])\$?([1-9]\d*)$/.exec(String(address));
  if (!m) throw new RangeError(`bad address: ${address}`);
  const col = m[1].toUpperCase().charCodeAt(0) - 64;
  const row = Number(m[2]);
  if (row > ROWS) throw new RangeError(`bad address: ${address}`);
  return { col, row };
}

export function formatAddress(col, row) {
  return colName(col) + row;
}

export function parseRange(range) {
  const parts = String(range).split(":");
  if (parts.length > 2) throw new RangeError(`bad range: ${range}`);
  const a = parseAddress(parts[0]);
  const b = parts.length === 2 ? parseAddress(parts[1]) : a;
  return {
    top: Math.min(a.row, b.row),
    bottom: Math.max(a.row, b.row),
    left: Math.min(a.col, b.col),
    right: Math.max(a.col, b.col),
  };
}

export function formatRange(r) {
  return `${formatAddress(r.left, r.top)}:${formatAddress(r.right, r.bottom)}`;
}

function* cellsIn(r) {
  for (let row = r.top; row <= r.bottom; row++) {
    for (let col = r.left; col <= r.right; col++) yield formatAddress(col, row);
  }
}

// ---- 数式の字句と構文 ----------------------------------------------------

const TOKEN = /(\s+)|("(?:[^"]|"")*")|(\$?[A-Za-z]\$?\d+(?![A-Za-z0-9_(]))|([A-Za-z_][A-Za-z0-9_]*)|(\d+(?:\.\d+)?)|(<>|<=|>=|[-+*/^&=<>(),:])|(.)/g;
const KINDS = ["space", "string", "ref", "name", "number", "op", "bad"];

export function tokenize(source) {
  const tokens = [];
  for (const m of source.matchAll(TOKEN)) {
    const index = KINDS.findIndex((_, i) => m[i + 1] !== undefined);
    tokens.push({ kind: KINDS[index], text: m[0] });
  }
  return tokens;
}

class FormulaError extends Error {
  constructor(code) {
    super(code);
    this.code = code;
  }
}

function parseFormula(source) {
  const tokens = tokenize(source).filter((t) => t.kind !== "space");
  let pos = 0;
  const peek = () => tokens[pos]?.text;
  const next = () => tokens[pos++];
  const expect = (text) => {
    if (next()?.text !== text) throw new FormulaError("#ERROR!");
  };

  const binary = (ops, sub) => () => {
    let node = sub();
    while (ops.includes(peek())) {
      const op = next().text;
      node = { type: "binary", op, left: node, right: sub() };
    }
    return node;
  };

  const primary = () => {
    const t = next();
    if (!t) throw new FormulaError("#ERROR!");
    if (t.kind === "number") return { type: "value", value: Number(t.text) };
    if (t.kind === "string") return { type: "value", value: t.text.slice(1, -1).replaceAll('""', '"') };
    if (t.kind === "ref") {
      if (peek() === ":") {
        next();
        const other = next();
        if (other?.kind !== "ref") throw new FormulaError("#ERROR!");
        return { type: "range", text: `${t.text}:${other.text}` };
      }
      return { type: "ref", text: t.text };
    }
    if (t.kind === "name") {
      if (peek() !== "(") {
        const upper = t.text.toUpperCase();
        if (upper === "TRUE" || upper === "FALSE") return { type: "value", value: upper === "TRUE" };
        return { type: "name", name: t.text };
      }
      next();
      const args = [];
      if (peek() !== ")") {
        args.push(comparison());
        while (peek() === ",") {
          next();
          args.push(comparison());
        }
      }
      expect(")");
      return { type: "call", name: t.text.toUpperCase(), args };
    }
    if (t.text === "(") {
      const node = comparison();
      expect(")");
      return node;
    }
    throw new FormulaError("#ERROR!");
  };
  const unary = () => {
    if (peek() === "-") {
      next();
      return { type: "negate", arg: unary() };
    }
    return primary();
  };
  const power = binary(["^"], unary);
  const product = binary(["*", "/"], power);
  const sum = binary(["+", "-"], product);
  const concat = binary(["&"], sum);
  const comparison = binary(["=", "<>", "<", "<=", ">", ">="], concat);

  const tree = comparison();
  if (pos !== tokens.length) throw new FormulaError("#ERROR!");
  return tree;
}

// ---- 関数 ---------------------------------------------------------------

const flat = (args) => args.flat(Infinity);
const numbers = (args) => flat(args).filter((v) => typeof v === "number");

function toNumber(v) {
  if (Array.isArray(v)) throw new FormulaError("#VALUE!");
  if (v === null || v === "") return 0;
  const n = Number(v);
  if (Number.isNaN(n)) throw new FormulaError("#VALUE!");
  return n;
}

function toText(v) {
  if (Array.isArray(v)) throw new FormulaError("#VALUE!");
  if (v === null) return "";
  if (typeof v === "boolean") return v ? "TRUE" : "FALSE";
  return String(v);
}

const FUNCTIONS = {
  SUM: (...args) => numbers(args).reduce((a, b) => a + b, 0),
  AVERAGE: (...args) => {
    const list = numbers(args);
    if (!list.length) throw new FormulaError("#DIV/0!");
    return list.reduce((a, b) => a + b, 0) / list.length;
  },
  MIN: (...args) => (numbers(args).length ? Math.min(...numbers(args)) : 0),
  MAX: (...args) => (numbers(args).length ? Math.max(...numbers(args)) : 0),
  COUNT: (...args) => numbers(args).length,
  COUNTA: (...args) => flat(args).filter((v) => v !== null && v !== "").length,
  IF: (cond, yes, no = false) => (toNumber(cond) ? yes : no),
  ROUND: (value, digits = 0) => {
    const k = 10 ** toNumber(digits);
    return Math.round(toNumber(value) * k) / k;
  },
  ABS: (value) => Math.abs(toNumber(value)),
  LOG10: (value) => Math.log10(toNumber(value)),
  ATAN2: (x, y) => Math.atan2(toNumber(y), toNumber(x)),
  LEN: (value) => toText(value).length,
  UPPER: (value) => toText(value).toUpperCase(),
  CONCAT: (...args) => flat(args).map(toText).join(""),
};

// ---- シート本体 ---------------------------------------------------------

export class Sheet {
  constructor(options = {}) {
    this.readOnly = Boolean(options.readOnly);
    this.maxUndo = options.maxUndo ?? 100;
    this.cells = new Map(); // "A1" -> 入力された文字列
    this.formats = new Map(); // "A1" -> { bold, color, numberFormat }
    this.comments = {}; // "A1" -> 文字列
    this.rowHeights = []; // [行番号, 高さ] の組。既定の高さの行は持たない
    this.colWidths = {}; // 列番号 -> 幅
    this.hiddenRows = new Set(); // 行番号
    this.names = {}; // 大文字の名前 -> "A1:B2"
    this.protectedRanges = []; // { top, bottom, left, right }
    this.frozenRows = 0;
    this.cursor = "A1";
    this.anchor = null; // 選択の始点。null なら選択なし
    this.revision = 0;
    this._nextRevision = 1;
    this._savedRevision = 0;
    this._undo = [];
    this._redo = [];
    this._listeners = [];
    this._batch = null;
    this._cache = new Map();
    this._clipboard = null;
  }

  // ---- 通知 -------------------------------------------------------------

  onChange(listener) {
    this._listeners.push(listener);
    return () => {
      this._listeners = this._listeners.filter((l) => l !== listener);
    };
  }

  _emit(event) {
    for (const listener of [...this._listeners]) listener(event);
  }

  // ---- 編集の共通処理 ----------------------------------------------------

  _snapshot() {
    return {
      cells: [...this.cells],
      formats: [...this.formats].map(([k, v]) => [k, { ...v }]),
      comments: { ...this.comments },
      rowHeights: this.rowHeights.map((p) => [...p]),
      colWidths: { ...this.colWidths },
      hiddenRows: [...this.hiddenRows],
      names: { ...this.names },
      protectedRanges: this.protectedRanges.map((r) => ({ ...r })),
      frozenRows: this.frozenRows,
      cursor: this.cursor,
      anchor: this.anchor,
    };
  }

  _restore(s) {
    this.cells = new Map(s.cells);
    this.formats = new Map(s.formats.map(([k, v]) => [k, { ...v }]));
    this.comments = { ...s.comments };
    this.rowHeights = s.rowHeights.map((p) => [...p]);
    this.colWidths = { ...s.colWidths };
    this.hiddenRows = new Set(s.hiddenRows);
    this.names = { ...s.names };
    this.protectedRanges = s.protectedRanges.map((r) => ({ ...r }));
    this.frozenRows = s.frozenRows;
    this.cursor = s.cursor;
    this.anchor = s.anchor;
    this._cache.clear();
  }

  _mutate(event, change) {
    if (this.readOnly) throw new ReadOnlyError();
    if (this._batch) {
      change();
      this._cache.clear();
      this._batch.events.push(event);
      return;
    }
    const before = this._snapshot();
    change();
    this._cache.clear();
    this._commit(before, event);
  }

  _commit(before, event) {
    const entry = { before, after: this._snapshot(), from: this.revision, to: this._nextRevision++ };
    this._undo.push(entry);
    if (this._undo.length > this.maxUndo) this._undo.shift();
    this._redo = [];
    this.revision = entry.to;
    this._emit(event);
  }

  // fn の中の変更をまとめて1回の undo にする。通知も最後に1回だけ。例外なら全部戻す。
  batch(fn) {
    if (this._batch) return fn();
    const before = this._snapshot();
    this._batch = { events: [] };
    let result;
    try {
      result = fn();
    } catch (error) {
      this._batch = null;
      this._restore(before);
      throw error;
    }
    const { events } = this._batch;
    this._batch = null;
    if (events.length) this._commit(before, { type: "batch", events });
    return result;
  }

  undo() {
    if (this.readOnly) throw new ReadOnlyError();
    const entry = this._undo.pop();
    if (!entry) return false;
    this._restore(entry.before);
    this._redo.push(entry);
    this.revision = entry.from;
    this._emit({ type: "undo" });
    return true;
  }

  redo() {
    if (this.readOnly) throw new ReadOnlyError();
    const entry = this._redo.pop();
    if (!entry) return false;
    this._restore(entry.after);
    this._undo.push(entry);
    this.revision = entry.to;
    this._emit({ type: "redo" });
    return true;
  }

  isModified() {
    return this.revision !== this._savedRevision;
  }

  markSaved() {
    this._savedRevision = this.revision;
  }

  // ---- 保護 --------------------------------------------------------------

  isProtected(address) {
    const { col, row } = parseAddress(address);
    return this.protectedRanges.some((r) => row >= r.top && row <= r.bottom && col >= r.left && col <= r.right);
  }

  protect(range) {
    const parsed = parseRange(range);
    this._mutate({ type: "protect", range }, () => {
      this.protectedRanges.push(parsed);
    });
  }

  unprotect(range) {
    const target = formatRange(parseRange(range));
    const index = this.protectedRanges.findIndex((r) => formatRange(r) === target);
    if (index < 0) return false;
    this._mutate({ type: "unprotect", range }, () => {
      this.protectedRanges.splice(index, 1);
    });
    return true;
  }

  _checkProtected(addresses) {
    for (const a of addresses) {
      if (this.isProtected(a)) throw new ProtectedError(a);
    }
  }

  // ---- セル --------------------------------------------------------------

  _key(address) {
    const { col, row } = parseAddress(address);
    return formatAddress(col, row);
  }

  _write(key, raw) {
    if (raw === "") this.cells.delete(key);
    else this.cells.set(key, raw);
  }

  setCell(address, input) {
    const key = this._key(address);
    const raw = input === null || input === undefined ? "" : String(input);
    if ((this.cells.get(key) ?? "") === raw) return false;
    this._checkProtected([key]);
    this._mutate({ type: "set", cells: [key] }, () => this._write(key, raw));
    return true;
  }

  getRaw(address) {
    return this.cells.get(this._key(address)) ?? "";
  }

  clearRange(range) {
    const keys = [...cellsIn(parseRange(range))].filter((k) => this.cells.has(k));
    if (!keys.length) return false;
    this._checkProtected(keys);
    this._mutate({ type: "clear", cells: keys }, () => {
      for (const k of keys) this.cells.delete(k);
    });
    return true;
  }

  // ---- 計算 --------------------------------------------------------------

  getValue(address) {
    return this._value(this._key(address), new Set());
  }

  getDisplay(address) {
    const value = this.getValue(address);
    if (value === null) return "";
    const format = this.formats.get(this._key(address))?.numberFormat;
    if (typeof value === "number") {
      if (format === "percent") return `${Math.round(value * 100)}%`;
      if (format === "comma") return value.toLocaleString("en-US");
      if (format === "fixed2") return value.toFixed(2);
    }
    return toText(value);
  }

  _value(key, visiting) {
    if (this._cache.has(key)) return this._cache.get(key);
    const raw = this.cells.get(key);
    let value;
    if (raw === undefined) value = null;
    else if (raw.startsWith("=")) {
      if (visiting.has(key)) return "#CYCLE!";
      visiting.add(key);
      try {
        value = this._eval(parseFormula(raw.slice(1)), visiting);
        if (Array.isArray(value)) value = "#VALUE!";
        if (typeof value === "number" && !Number.isFinite(value)) value = "#NUM!";
      } catch (error) {
        if (!(error instanceof FormulaError)) throw error;
        value = error.code;
      }
      visiting.delete(key);
    } else if (raw.trim() !== "" && !Number.isNaN(Number(raw))) value = Number(raw);
    else value = raw;
    this._cache.set(key, value);
    return value;
  }

  _cellForFormula(key, visiting) {
    const value = this._value(key, visiting);
    if (typeof value === "string" && /^#[A-Z0-9/]+[!?]$/.test(value)) throw new FormulaError(value);
    return value;
  }

  _rangeValues(range, visiting) {
    let parsed;
    try {
      parsed = parseRange(range);
    } catch {
      throw new FormulaError("#REF!");
    }
    return [...cellsIn(parsed)].map((k) => this._cellForFormula(k, visiting));
  }

  _eval(node, visiting) {
    switch (node.type) {
      case "value":
        return node.value;
      case "ref": {
        let key;
        try {
          key = this._key(node.text);
        } catch {
          throw new FormulaError("#REF!");
        }
        return this._cellForFormula(key, visiting);
      }
      case "range":
        return this._rangeValues(node.text, visiting);
      case "name": {
        const range = this.names[node.name.toUpperCase()];
        if (!range) throw new FormulaError("#NAME?");
        const values = this._rangeValues(range, visiting);
        return values.length === 1 ? values[0] : values;
      }
      case "call": {
        const fn = Object.hasOwn(FUNCTIONS, node.name) ? FUNCTIONS[node.name] : null;
        if (!fn) throw new FormulaError("#NAME?");
        return fn(...node.args.map((a) => this._eval(a, visiting)));
      }
      case "negate":
        return -toNumber(this._eval(node.arg, visiting));
      default: {
        const left = this._eval(node.left, visiting);
        const right = this._eval(node.right, visiting);
        return this._operate(node.op, left, right);
      }
    }
  }

  _operate(op, left, right) {
    switch (op) {
      case "&":
        return toText(left) + toText(right);
      case "=":
        return left === right;
      case "<>":
        return left !== right;
      case "<":
        return toNumber(left) < toNumber(right);
      case "<=":
        return toNumber(left) <= toNumber(right);
      case ">":
        return toNumber(left) > toNumber(right);
      case ">=":
        return toNumber(left) >= toNumber(right);
      case "+":
        return toNumber(left) + toNumber(right);
      case "-":
        return toNumber(left) - toNumber(right);
      case "*":
        return toNumber(left) * toNumber(right);
      case "/":
        if (toNumber(right) === 0) throw new FormulaError("#DIV/0!");
        return toNumber(left) / toNumber(right);
      default:
        return toNumber(left) ** toNumber(right);
    }
  }

  // ---- 書式とコメント ----------------------------------------------------

  setFormat(range, format) {
    const keys = [...cellsIn(parseRange(range))];
    this._mutate({ type: "format", cells: keys }, () => {
      for (const k of keys) {
        const merged = { ...this.formats.get(k), ...format };
        for (const [name, value] of Object.entries(merged)) {
          if (value === null || value === false) delete merged[name];
        }
        if (Object.keys(merged).length) this.formats.set(k, merged);
        else this.formats.delete(k);
      }
    });
  }

  getFormat(address) {
    return { ...this.formats.get(this._key(address)) };
  }

  setComment(address, text) {
    const key = this._key(address);
    this._mutate({ type: "comment", cells: [key] }, () => {
      if (text) this.comments[key] = String(text);
      else delete this.comments[key];
    });
  }

  getComment(address) {
    return this.comments[this._key(address)] ?? "";
  }

  // ---- 行と列 ------------------------------------------------------------

  setRowHeight(row, height) {
    if (!Number.isInteger(row) || row < 1 || row > ROWS) throw new RangeError("row");
    this._mutate({ type: "rowHeight", row }, () => {
      this.rowHeights = this.rowHeights.filter(([r]) => r !== row);
      if (height !== DEFAULT_HEIGHT) this.rowHeights.push([row, height]);
    });
  }

  getRowHeight(row) {
    return this.rowHeights.find(([r]) => r === row)?.[1] ?? DEFAULT_HEIGHT;
  }

  setColWidth(col, width) {
    if (!Number.isInteger(col) || col < 1 || col > COLS) throw new RangeError("col");
    this._mutate({ type: "colWidth", col }, () => {
      if (width === DEFAULT_WIDTH) delete this.colWidths[col];
      else this.colWidths[col] = width;
    });
  }

  getColWidth(col) {
    return this.colWidths[col] ?? DEFAULT_WIDTH;
  }

  hideRows(from, to = from) {
    if (!(from >= 1 && to <= ROWS && from <= to)) throw new RangeError("rows");
    this._mutate({ type: "hideRows", from, to }, () => {
      for (let r = from; r <= to; r++) this.hiddenRows.add(r);
    });
  }

  showRows(from, to = from) {
    this._mutate({ type: "showRows", from, to }, () => {
      for (let r = from; r <= to; r++) this.hiddenRows.delete(r);
    });
  }

  isRowHidden(row) {
    return this.hiddenRows.has(row);
  }

  freezeRows(count) {
    if (!Number.isInteger(count) || count < 0 || count > ROWS) throw new RangeError("count");
    this._mutate({ type: "freeze", count }, () => {
      this.frozenRows = count;
    });
  }

  insertRows(at, count = 1) {
    if (!Number.isInteger(at) || at < 1 || at > ROWS || !Number.isInteger(count) || count < 1) throw new RangeError("insertRows");
    if (this.readOnly) throw new ReadOnlyError();
    if (this.protectedRanges.some((r) => r.top < at && at <= r.bottom)) throw new ProtectedError(`row ${at}`);
    for (const key of [...this.cells.keys(), ...this.formats.keys(), ...Object.keys(this.comments)]) {
      const { row } = parseAddress(key);
      if (row >= at && row + count > ROWS) throw new RangeError("insertRows: out of sheet");
    }
    const move = (row) => (row >= at ? row + count : row);
    const clamp = (row) => Math.min(move(row), ROWS);
    const key = (k) => {
      const { col, row } = parseAddress(k);
      return formatAddress(col, move(row));
    };
    const range = (r) => ({ ...r, top: clamp(r.top), bottom: clamp(r.bottom) });
    const formula = (raw) =>
      raw.startsWith("=")
        ? "=" + tokenize(raw.slice(1)).map((t) => (t.kind === "ref" ? t.text.replace(/\d+$/, (d) => (Number(d) >= at ? Math.min(Number(d) + count, ROWS) : d)) : t.text)).join("")
        : raw;
    this._mutate({ type: "insertRows", at, count }, () => {
      this.cells = new Map([...this.cells].map(([k, raw]) => [key(k), formula(raw)]));
      this.formats = new Map([...this.formats].map(([k, v]) => [key(k), v]));
      if (at > 1) {
        for (let col = 1; col <= COLS; col++) {
          const above = this.formats.get(formatAddress(col, at - 1));
          if (!above) continue;
          for (let row = at; row < at + count && row <= ROWS; row++) this.formats.set(formatAddress(col, row), { ...above });
        }
      }
      this.comments = Object.fromEntries(Object.entries(this.comments).map(([k, v]) => [key(k), v]));
      this.rowHeights = this.rowHeights.map(([r, h]) => [move(r), h]).filter(([r]) => r <= ROWS);
      this.hiddenRows = new Set([...this.hiddenRows].map(move).filter((r) => r <= ROWS));
      this.names = Object.fromEntries(Object.entries(this.names).map(([n, r]) => [n, formatRange(range(parseRange(r)))]));
      this.protectedRanges = this.protectedRanges.map(range);
      if (at <= this.frozenRows) this.frozenRows = Math.min(this.frozenRows + count, ROWS);
      this.cursor = formatAddress(parseAddress(this.cursor).col, clamp(parseAddress(this.cursor).row));
      if (this.anchor) this.anchor = formatAddress(parseAddress(this.anchor).col, clamp(parseAddress(this.anchor).row));
    });
  }

  // ---- 名前つき範囲 ------------------------------------------------------

  defineName(name, range) {
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name) || /^[A-Za-z]\d+$/.test(name)) throw new RangeError("name");
    const normal = formatRange(parseRange(range));
    this._mutate({ type: "name", name }, () => {
      this.names[name.toUpperCase()] = normal;
    });
  }

  removeName(name) {
    const key = String(name).toUpperCase();
    if (!Object.hasOwn(this.names, key)) return false;
    this._mutate({ type: "name", name }, () => {
      delete this.names[key];
    });
    return true;
  }

  getName(name) {
    return this.names[String(name).toUpperCase()] ?? null;
  }

  // ---- カーソルと選択(undo の単位にはならない) ---------------------------

  setCursor(address) {
    this.cursor = this._key(address);
    this.anchor = null;
  }

  select(from, to) {
    this.anchor = this._key(from);
    this.cursor = this._key(to);
  }

  selection() {
    return formatRange(parseRange(this.anchor ? `${this.anchor}:${this.cursor}` : this.cursor));
  }

  // ---- コピーと貼り付け --------------------------------------------------

  copy(range) {
    const r = parseRange(range);
    this._clipboard = {
      origin: { col: r.left, row: r.top },
      height: r.bottom - r.top + 1,
      width: r.right - r.left + 1,
      items: [...cellsIn(r)].map((k) => {
        const { col, row } = parseAddress(k);
        return { dc: col - r.left, dr: row - r.top, raw: this.cells.get(k) ?? "" };
      }),
    };
  }

  // 数式の中の参照のうち、$ のない列と行を (dc, dr) だけずらす
  _translate(raw, dc, dr) {
    if (!raw.startsWith("=")) return raw;
    const out = tokenize(raw.slice(1)).map((t) => {
      if (t.kind !== "ref") return t.text;
      const [, cAbs, letter, rAbs, digits] = /^(\$?)([A-Za-z])(\$?)(\d+)$/.exec(t.text);
      const col = letter.toUpperCase().charCodeAt(0) - 64 + (cAbs ? 0 : dc);
      const row = Number(digits) + (rAbs ? 0 : dr);
      if (col < 1 || col > COLS || row < 1 || row > ROWS) return "#REF!";
      return cAbs + colName(col) + rAbs + row;
    });
    return "=" + out.join("");
  }

  paste(address) {
    if (!this._clipboard) return false;
    const to = parseAddress(address);
    const { origin, items } = this._clipboard;
    const writes = [];
    for (const item of items) {
      const col = to.col + item.dc;
      const row = to.row + item.dr;
      if (col > COLS || row > ROWS) throw new RangeError("paste out of sheet");
      writes.push([formatAddress(col, row), this._translate(item.raw, to.col - origin.col, to.row - origin.row)]);
    }
    this._checkProtected(writes.map(([k]) => k));
    this._mutate({ type: "paste", cells: writes.map(([k]) => k) }, () => {
      for (const [k, raw] of writes) this._write(k, raw);
    });
    return true;
  }

  fillDown(range) {
    const r = parseRange(range);
    const writes = [];
    for (let col = r.left; col <= r.right; col++) {
      const source = this.cells.get(formatAddress(col, r.top)) ?? "";
      for (let row = r.top + 1; row <= r.bottom; row++) {
        writes.push([formatAddress(col, row), this._translate(source, 0, row - r.top)]);
      }
    }
    if (!writes.length) return false;
    this._checkProtected(writes.map(([k]) => k));
    this._mutate({ type: "fill", cells: writes.map(([k]) => k) }, () => {
      for (const [k, raw] of writes) this._write(k, raw);
    });
    return true;
  }

  // ---- 並べ替えと検索 ----------------------------------------------------

  sortRange(range, byColumn, descending = false) {
    const r = parseRange(range);
    const col = byColumn.toUpperCase().charCodeAt(0) - 64;
    if (col < r.left || col > r.right) throw new RangeError("column");
    const rows = [];
    for (let row = r.top; row <= r.bottom; row++) {
      const raws = [];
      for (let c = r.left; c <= r.right; c++) raws.push(this.cells.get(formatAddress(c, row)) ?? "");
      rows.push({ row, raws, key: this.getValue(formatAddress(col, row)) });
    }
    const rank = (v) => (v === null ? 2 : typeof v === "number" ? 0 : 1);
    rows.sort((a, b) => {
      if (rank(a.key) !== rank(b.key)) return rank(a.key) - rank(b.key);
      const order = a.key < b.key ? -1 : a.key > b.key ? 1 : 0;
      return descending ? -order : order;
    });
    const writes = [];
    rows.forEach((item, i) => {
      item.raws.forEach((raw, j) => {
        writes.push([formatAddress(r.left + j, r.top + i), this._translate(raw, 0, r.top + i - item.row)]);
      });
    });
    this._checkProtected(writes.map(([k]) => k));
    this._mutate({ type: "sort", cells: writes.map(([k]) => k) }, () => {
      for (const [k, raw] of writes) this._write(k, raw);
    });
  }

  find(text) {
    const query = String(text).toLowerCase();
    if (!query) return [];
    return [...this.cells.keys()]
      .filter((k) => this.getDisplay(k).toLowerCase().includes(query))
      .sort((a, b) => {
        const x = parseAddress(a);
        const y = parseAddress(b);
        return x.row - y.row || x.col - y.col;
      });
  }

  // ---- 保存と読み込み ----------------------------------------------------

  usedRange() {
    let bottom = 0;
    let right = 0;
    for (const key of this.cells.keys()) {
      const { col, row } = parseAddress(key);
      bottom = Math.max(bottom, row);
      right = Math.max(right, col);
    }
    return bottom ? formatRange({ top: 1, left: 1, bottom, right }) : null;
  }

  toCSV() {
    const used = this.usedRange();
    if (!used) return "";
    const r = parseRange(used);
    const quote = (s) => (/[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s);
    const lines = [];
    for (let row = r.top; row <= r.bottom; row++) {
      const line = [];
      for (let col = r.left; col <= r.right; col++) line.push(quote(this.getDisplay(formatAddress(col, row))));
      lines.push(line.join(","));
    }
    return lines.join("\n");
  }

  toJSON() {
    return {
      cells: Object.fromEntries(this.cells),
      formats: Object.fromEntries(this.formats),
      comments: { ...this.comments },
      rowHeights: [...this.rowHeights].sort((a, b) => a[0] - b[0]),
      colWidths: { ...this.colWidths },
      hiddenRows: [...this.hiddenRows].sort((a, b) => a - b),
      names: { ...this.names },
      protectedRanges: this.protectedRanges.map(formatRange),
      frozenRows: this.frozenRows,
    };
  }

  static fromJSON(data, options) {
    const sheet = new Sheet(options);
    sheet.cells = new Map(Object.entries(data.cells ?? {}));
    sheet.formats = new Map(Object.entries(data.formats ?? {}).map(([k, v]) => [k, { ...v }]));
    sheet.comments = { ...data.comments };
    sheet.rowHeights = (data.rowHeights ?? []).map((p) => [...p]);
    sheet.colWidths = { ...data.colWidths };
    sheet.hiddenRows = new Set(data.hiddenRows ?? []);
    sheet.names = { ...data.names };
    sheet.protectedRanges = (data.protectedRanges ?? []).map(parseRange);
    sheet.frozenRows = data.frozenRows ?? 0;
    return sheet;
  }
}
