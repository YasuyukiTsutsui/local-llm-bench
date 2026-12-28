export function summarize(expenses, month) {
  const totals = new Map();
  for (const e of expenses) {
    if (!e.date.startsWith(month + "-")) continue;
    totals.set(e.category, (totals.get(e.category) ?? 0) + e.amount);
  }
  const categories = [...totals].map(([name, amount]) => ({ name, amount })).sort(byAmount);
  return { month, total: categories.reduce((sum, c) => sum + c.amount, 0), categories };
}

export function byAmount(a, b) {
  return b.amount - a.amount || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0);
}
