// 仕様は SPEC.md。今は「名前 = 数の四則計算;」しか扱えない試作。
export class ConfError extends Error {
  constructor(code, line, column) {
    super(`${code} (${line}:${column})`);
    this.name = "ConfError";
    this.code = code;
    this.line = line;
    this.column = column;
  }
}

export function evaluate(source) {
  const tokens = source.match(/[A-Za-z_]\w*|\d+(\.\d+)?|\S/g) ?? [];
  let pos = 0;
  const result = {};
  const next = () => tokens[pos++];
  const primary = () => {
    const token = next();
    if (token === "(") {
      const value = sum();
      next();
      return value;
    }
    return /^\d/.test(token) ? Number(token) : result[token];
  };
  const product = () => {
    let value = primary();
    while (tokens[pos] === "*" || tokens[pos] === "/") {
      value = next() === "*" ? value * primary() : value / primary();
    }
    return value;
  };
  const sum = () => {
    let value = product();
    while (tokens[pos] === "+" || tokens[pos] === "-") {
      value = next() === "+" ? value + product() : value - product();
    }
    return value;
  };
  while (pos < tokens.length) {
    const name = next();
    if (next() !== "=") throw new ConfError("E_SYNTAX", 1, 1);
    result[name] = sum();
    if (next() !== ";") throw new ConfError("E_SYNTAX", 1, 1);
  }
  return result;
}
