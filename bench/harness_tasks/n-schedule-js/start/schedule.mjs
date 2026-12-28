// 仕様は SPEC.md。今は繰り返しのない予定だけ。
export class ScheduleError extends Error {
  constructor(code) {
    super(code);
    this.name = "ScheduleError";
    this.code = code;
  }
}

export function expand(events, from, to) {
  return events
    .filter((e) => e.date >= from && e.date <= to)
    .map((e) => ({ id: e.id, originalDate: e.date, date: e.date, time: e.time, duration: e.duration, title: e.title }))
    .sort((a, b) => a.date.localeCompare(b.date) || a.time.localeCompare(b.time));
}
