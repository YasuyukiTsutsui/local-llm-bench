// 仕様は SPEC.md。今は版1の、きれいなデータだけ。
export class MigrationError extends Error {
  constructor(code) {
    super(code);
    this.name = "MigrationError";
    this.code = code;
  }
}

export function migrate(raw) {
  const old = JSON.parse(raw);
  const habits = {};
  old.habits.forEach((name, i) => {
    habits[`h${i + 1}`] = { name, archived: false, target: { per: "week", times: 7 }, order: i };
  });
  const records = {};
  for (const [date, names] of Object.entries(old.log)) {
    records[date] = {};
    for (const name of names) records[date][`h${old.habits.indexOf(name) + 1}`] = 1;
  }
  return { data: { version: 4, habits, records }, warnings: [] };
}
