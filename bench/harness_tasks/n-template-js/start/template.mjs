// 仕様は SPEC.md。今は {{ 値 }} と {{#if 名前}}…{{/if}} だけ。
export class TemplateError extends Error {
  constructor(code, line) {
    super(`${code} (line ${line})`);
    this.name = "TemplateError";
    this.code = code;
    this.line = line;
  }
}

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };

function lookup(data, path) {
  return path.split(".").reduce((v, key) => v?.[key], data);
}

export function render(template, data, options = {}) {
  const withIf = template.replace(/\{\{#if ([\w.]+)\}\}([\s\S]*?)\{\{\/if\}\}/g, (_, path, body) =>
    lookup(data, path) ? body : "",
  );
  return withIf.replace(/\{\{\s*([\w.]+)\s*\}\}/g, (_, path) =>
    String(lookup(data, path) ?? "").replace(/[&<>"]/g, (c) => ESCAPES[c]),
  );
}
