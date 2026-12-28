import { yen } from "./money.js";
import { padEnd, width } from "./width.js";

export function renderText(summary) {
  const names = summary.categories.map((c) => c.name);
  const size = Math.max(width("合計"), ...names.map(width));
  const lines = [`${summary.month} の支出`];
  for (const c of summary.categories) lines.push(`${padEnd(c.name, size)}  ${yen(c.amount)}`);
  lines.push(`${padEnd("合計", size)}  ${yen(summary.total)}`);
  return lines.join("\n") + "\n";
}
