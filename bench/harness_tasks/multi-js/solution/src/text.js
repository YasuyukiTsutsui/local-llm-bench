import { yen } from "./money.js";
import { padEnd, width } from "./width.js";

export function renderText(summary) {
  const names = summary.categories.map((c) => c.name);
  const size = Math.max(width("合計"), ...names.map(width));
  const lines = [`${summary.month} の支出`];
  const marks = { warn: "  [注意]", over: "  [超過]", ok: "" };
  for (const c of summary.categories) {
    const extra = c.status ? `  / ${yen(c.budget)}  残り ${yen(c.remaining)}${marks[c.status]}` : "";
    lines.push(`${padEnd(c.name, size)}  ${yen(c.amount)}${extra}`);
  }
  lines.push(`${padEnd("合計", size)}  ${yen(summary.total)}`);
  return lines.join("\n") + "\n";
}
