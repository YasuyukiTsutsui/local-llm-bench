// 仕様は SPEC.md。今は、平らなオブジェクトの diff と apply だけの仮の実装。
export class PatchError extends Error {
  constructor(code, index) {
    super(`${code} (op ${index})`);
    this.name = "PatchError";
    this.code = code;
    this.index = index;
  }
}

export function diff(a, b) {
  const ops = [];
  for (const key in a) {
    if (!(key in b)) ops.push({ op: "remove", path: [key], old: a[key] });
    else if (a[key] !== b[key]) ops.push({ op: "replace", path: [key], old: a[key], value: b[key] });
  }
  for (const key in b) {
    if (!(key in a)) ops.push({ op: "add", path: [key], value: b[key] });
  }
  return ops;
}

export function apply(doc, ops) {
  for (const o of ops) {
    if (o.op === "remove") delete doc[o.path[0]];
    else doc[o.path[0]] = o.value;
  }
  return doc;
}
