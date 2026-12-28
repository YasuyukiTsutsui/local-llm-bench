export class PatchError extends Error {
  constructor(code, index) {
    super(`${code} (op ${index})`);
    this.name = "PatchError";
    this.code = code;
    this.index = index;
  }
}

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const has = (o, k) => Object.hasOwn(o, k);
const put = (o, k, value) => Object.defineProperty(o, k, { value, enumerable: true, writable: true, configurable: true });

function copy(v) {
  if (Array.isArray(v)) return v.map(copy);
  if (!isObj(v)) return v;
  const out = {};
  for (const k of Object.keys(v)) put(out, k, copy(v[k]));
  return out;
}

function same(a, b) {
  if (a === b) return true;
  if (Array.isArray(a)) return Array.isArray(b) && a.length === b.length && a.every((x, i) => same(x, b[i]));
  if (!isObj(a) || !isObj(b)) return false;
  const ka = Object.keys(a);
  return ka.length === Object.keys(b).length && ka.every((k) => has(b, k) && same(a[k], b[k]));
}

export function diff(a, b, path = []) {
  if (same(a, b)) return [];
  const ops = [];
  if (isObj(a) && isObj(b)) {
    for (const k of [...new Set([...Object.keys(a), ...Object.keys(b)])].sort()) {
      const p = [...path, k];
      if (!has(b, k)) ops.push({ op: "remove", path: p, old: copy(a[k]) });
      else if (!has(a, k)) ops.push({ op: "add", path: p, value: copy(b[k]) });
      else ops.push(...diff(a[k], b[k], p));
    }
  } else if (Array.isArray(a) && Array.isArray(b)) {
    const n = Math.min(a.length, b.length);
    for (let i = 0; i < n; i++) ops.push(...diff(a[i], b[i], [...path, i]));
    for (let i = n; i < b.length; i++) ops.push({ op: "add", path: [...path, i], value: copy(b[i]) });
    for (let i = a.length - 1; i >= n; i--) ops.push({ op: "remove", path: [...path, i], old: copy(a[i]) });
  } else {
    ops.push({ op: "replace", path: [...path], old: copy(a), value: copy(b) });
  }
  return ops;
}

export function apply(doc, ops) {
  const root = { v: copy(doc) };
  ops.forEach((o, index) => {
    const fail = (code) => {
      throw new PatchError(code, index);
    };
    const path = ["v", ...o.path];
    let parent = root;
    for (let i = 0; i < path.length - 1; i++) {
      const k = path[i];
      if (Array.isArray(parent)) {
        if (!Number.isInteger(k) || k < 0 || k >= parent.length) fail("E_PATH");
      } else if (typeof k !== "string" || !has(parent, k)) fail("E_PATH");
      parent = parent[k];
      if (parent === null || typeof parent !== "object") fail("E_PATH");
    }
    const key = path.at(-1);
    if (!o.path.length && o.op !== "replace") fail("E_PATH");
    if (Array.isArray(parent)) {
      const max = o.op === "add" ? parent.length : parent.length - 1;
      if (!Number.isInteger(key) || key < 0 || key > max) fail("E_PATH");
      if (o.op === "add") return parent.splice(key, 0, copy(o.value));
    } else {
      if (typeof key !== "string") fail("E_PATH");
      if (o.op === "add") {
        if (has(parent, key)) fail("E_EXISTS");
        return put(parent, key, copy(o.value));
      }
      if (!has(parent, key)) fail("E_MISSING");
    }
    if (!same(parent[key], o.old)) fail("E_MISMATCH");
    if (o.op === "replace") put(parent, key, copy(o.value));
    else if (Array.isArray(parent)) parent.splice(key, 1);
    else delete parent[key];
  });
  return root.v;
}

export function invert(ops) {
  return [...ops].reverse().map((o) => {
    const path = [...o.path];
    if (o.op === "add") return { op: "remove", path, old: copy(o.value) };
    if (o.op === "remove") return { op: "add", path, value: copy(o.old) };
    return { op: "replace", path, old: copy(o.value), value: copy(o.old) };
  });
}

const prefix = (p, q) => p.length <= q.length && p.every((x, i) => x === q[i]);

function shifts(x, y) {
  if (x.op === "replace" || typeof x.path.at(-1) !== "number") return false;
  const parent = x.path.slice(0, -1);
  const next = y.path[parent.length];
  return prefix(parent, y.path) && typeof next === "number" && next >= x.path.at(-1);
}

export function conflicts(opsA, opsB) {
  const out = [];
  opsA.forEach((x, a) =>
    opsB.forEach((y, b) => {
      const identical = x.op === y.op && x.path.length === y.path.length && prefix(x.path, y.path) && same(x.value, y.value) && same(x.old, y.old);
      if (!identical && (prefix(x.path, y.path) || prefix(y.path, x.path) || shifts(x, y) || shifts(y, x))) out.push({ a, b });
    }),
  );
  return out;
}
