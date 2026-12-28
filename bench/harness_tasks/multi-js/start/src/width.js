export function width(text) {
  return [...text].reduce((sum, ch) => sum + (ch.codePointAt(0) < 0x80 || (ch >= "｡" && ch <= "ﾟ") ? 1 : 2), 0);
}

export function padEnd(text, size) {
  return text + " ".repeat(Math.max(0, size - width(text)));
}
