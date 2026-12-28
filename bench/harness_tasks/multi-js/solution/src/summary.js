export function summarize(expenses, month, budgets = new Map(), warnAt = 80) {
  const totals = new Map();
  for (const e of expenses) {
    if (!e.date.startsWith(month + "-")) continue;
    totals.set(e.category, (totals.get(e.category) ?? 0) + e.amount);
  }
  for (const name of budgets.keys()) if (!totals.has(name)) totals.set(name, 0);
  const categories = [...totals].map(([name, amount]) => {
    if (!budgets.has(name)) return { name, amount };
    const budget = budgets.get(name);
    const status = amount > budget ? "over" : budget > 0 && amount * 100 >= budget * warnAt ? "warn" : "ok";
    return { name, amount, budget, remaining: budget - amount, status };
  }).sort(byAmount);
  const result = { month, total: categories.reduce((sum, c) => sum + c.amount, 0), categories };
  if (budgets.size) {
    result.over_count = categories.filter((c) => c.status === "over").length;
    result.warn_count = categories.filter((c) => c.status === "warn").length;
  }
  return result;
}

export function byAmount(a, b) {
  return b.amount - a.amount || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0);
}
