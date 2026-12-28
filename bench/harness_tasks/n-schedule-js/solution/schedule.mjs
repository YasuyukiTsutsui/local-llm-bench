export class ScheduleError extends Error {
  constructor(code) {
    super(code);
    this.name = "ScheduleError";
    this.code = code;
  }
}

const DAY = 86400000;
const DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"];
const toMs = (s) => {
  if (typeof s !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return null;
  const ms = Date.parse(s + "T00:00:00Z");
  return Number.isNaN(ms) || new Date(ms).toISOString().slice(0, 10) !== s ? null : ms;
};
const toDate = (ms) => new Date(ms).toISOString().slice(0, 10);
const positive = (n) => Number.isInteger(n) && n >= 1;
const fail = (code) => {
  throw new ScheduleError(code);
};
const date = (s) => toMs(s) ?? fail("E_DATE");
const time = (s) => (typeof s === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(s) ? s : fail("E_TIME"));
const duration = (n) => (positive(n) ? n : fail("E_DURATION"));

function validate(e) {
  date(e.date);
  time(e.time);
  duration(e.duration);
  const r = e.repeat;
  if (r) {
    if (!["daily", "weekly", "monthly"].includes(r.freq)) fail("E_REPEAT");
    if (r.interval !== undefined && !positive(r.interval)) fail("E_REPEAT");
    if (r.count !== undefined && !positive(r.count)) fail("E_REPEAT");
    if (r.count !== undefined && r.until !== undefined) fail("E_REPEAT");
    if (r.days !== undefined && (r.freq !== "weekly" || !r.days.length || r.days.some((d) => !DAYS.includes(d)))) fail("E_REPEAT");
    if (r.until !== undefined) date(r.until);
  }
  (e.exceptions ?? []).forEach(date);
  for (const [key, o] of Object.entries(e.overrides ?? {})) {
    date(key);
    if (o.date !== undefined) date(o.date);
    if (o.time !== undefined) time(o.time);
    if (o.duration !== undefined) duration(o.duration);
  }
}

// 元の日付を順に返す。limit より後は返さない
function* originals(e, limit) {
  const start = toMs(e.date);
  const r = e.repeat;
  if (!r) {
    yield start;
    return;
  }
  const step = r.interval ?? 1;
  const end = Math.min(limit, r.until === undefined ? Infinity : toMs(r.until));
  let n = r.count ?? Infinity;
  function* emit(ms) {
    if (ms >= start && ms <= end && n > 0) {
      n--;
      yield ms;
    }
  }
  const first = new Date(start);
  const monday = start - ((first.getUTCDay() + 6) % 7) * DAY;
  const days = r.days ? DAYS.filter((d) => r.days.includes(d)).map((d) => DAYS.indexOf(d)) : [(first.getUTCDay() + 6) % 7];
  for (let i = 0; n > 0; i += step) {
    if (r.freq === "daily") {
      const ms = start + i * DAY;
      if (ms > end) return;
      yield* emit(ms);
    } else if (r.freq === "weekly") {
      const week = monday + i * 7 * DAY;
      if (week > end) return;
      for (const d of days) yield* emit(week + d * DAY);
    } else {
      const y = first.getUTCFullYear();
      const m = first.getUTCMonth() + i;
      if (Date.UTC(y, m, 1) > end) return;
      const ms = Date.UTC(y, m, first.getUTCDate());
      if (new Date(ms).getUTCDate() === first.getUTCDate()) yield* emit(ms);
    }
  }
}

const order = (a, b) => (a.date + a.time < b.date + b.time ? -1 : a.date + a.time > b.date + b.time ? 1 : a.id < b.id ? -1 : a.id > b.id ? 1 : 0);

export function expand(events, from, to) {
  if (toMs(from) === null || toMs(to) === null || from > to) throw new RangeError("range");
  events.forEach(validate);
  const out = [];
  for (const e of events) {
    const overrides = e.overrides ?? {};
    // 範囲より後の回が、範囲の中へ移動してくることがある
    const limit = Math.max(toMs(to), ...Object.keys(overrides).map(toMs));
    const excluded = new Set(e.exceptions ?? []);
    for (const ms of originals(e, limit)) {
      const originalDate = toDate(ms);
      const o = Object.hasOwn(overrides, originalDate) ? overrides[originalDate] : {};
      if (excluded.has(originalDate) || o.cancelled) continue;
      const occ = { id: e.id, originalDate, date: o.date ?? originalDate, time: o.time ?? e.time, duration: o.duration ?? e.duration, title: o.title ?? e.title };
      if (occ.date >= from && occ.date <= to) out.push(occ);
    }
  }
  return out.sort(order);
}

export function conflicts(events, from, to) {
  const list = expand(events, from, to);
  const start = (o) => toMs(o.date) / 60000 + Number(o.time.slice(0, 2)) * 60 + Number(o.time.slice(3));
  const out = [];
  for (let i = 0; i < list.length; i++) {
    for (let j = i + 1; j < list.length; j++) {
      if (start(list[j]) < start(list[i]) + list[i].duration) out.push([list[i], list[j]]);
    }
  }
  return out;
}
