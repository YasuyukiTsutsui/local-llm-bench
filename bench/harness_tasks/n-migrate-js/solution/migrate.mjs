export class MigrationError extends Error {
  constructor(code) {
    super(code);
    this.name = "MigrationError";
    this.code = code;
  }
}

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const fail = (code) => {
  throw new MigrationError(code);
};
const realDate = (s) => {
  if (typeof s !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return false;
  const ms = Date.parse(s + "T00:00:00Z");
  return !Number.isNaN(ms) && new Date(ms).toISOString().slice(0, 10) === s;
};
const idNumber = (id) => Number(id.slice(1));

function from1(d, warn) {
  const habits = [];
  const byName = new Map();
  const add = (name) => {
    const habit = { id: `h${habits.length + 1}`, name };
    habits.push(habit);
    byName.set(name.toLowerCase(), habit.id);
    return habit.id;
  };
  d.habits.forEach((n, i) => {
    if (typeof n !== "string") return warn("W_BAD_ENTRY", i);
    const name = n.trim();
    if (!name) return warn("W_EMPTY_NAME", i);
    if (byName.has(name.toLowerCase())) return warn("W_DUPLICATE_NAME", name);
    add(name);
  });
  const seen = new Map();
  for (const [key, names] of Object.entries(d.log)) {
    const m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(key);
    const date = m && `${m[1]}-${m[2].padStart(2, "0")}-${m[3].padStart(2, "0")}`;
    if (!date || !realDate(date) || !Array.isArray(names)) {
      warn("W_BAD_DATE", key);
      continue;
    }
    names.forEach((n, i) => {
      const name = typeof n === "string" ? n.trim() : "";
      if (!name) return warn("W_BAD_ENTRY", i);
      let id = byName.get(name.toLowerCase());
      if (!id) {
        id = add(name);
        warn("W_UNKNOWN_HABIT", name);
      }
      seen.set(`${date} ${id}`, { habit: id, date });
    });
  }
  const records = [...seen.values()].sort((a, b) => a.date.localeCompare(b.date) || idNumber(a.habit) - idNumber(b.habit));
  const { log, ...rest } = d;
  return { ...rest, version: 2, habits, records };
}

function from2(d, warn) {
  const habits = d.habits.map((h) => ({ ...h, archived: false, target: { type: "daily" } }));
  const ids = new Set(habits.map((h) => h.id));
  const merged = new Map();
  d.records.forEach((r, i) => {
    if (!isObj(r) || !realDate(r.date)) return warn("W_BAD_ENTRY", i);
    if (!ids.has(r.habit)) return warn("W_UNKNOWN_HABIT", r.habit);
    const key = JSON.stringify([r.habit, r.date]);
    if (merged.has(key)) merged.get(key).count++;
    else merged.set(key, { habitId: r.habit, date: r.date, count: 1 });
  });
  return { ...d, version: 3, habits, records: [...merged.values()] };
}

function from3(d, warn) {
  const habits = {};
  d.habits.forEach((h, order) => {
    const t = h.target;
    let times = 7;
    if (t?.type === "weekly" && Number.isInteger(t.times)) {
      times = Math.min(7, Math.max(1, t.times));
      if (times !== t.times) warn("W_TARGET", h.id);
    } else if (t?.type !== "daily") warn("W_TARGET", h.id);
    habits[h.id] = { name: h.name, archived: h.archived === true, target: { per: "week", times }, order };
  });
  const records = {};
  d.records.forEach((r, i) => {
    if (!isObj(r) || !realDate(r.date)) return warn("W_BAD_ENTRY", i);
    if (!Object.hasOwn(habits, r.habitId)) return warn("W_UNKNOWN_HABIT", r.habitId);
    if (!Number.isInteger(r.count) || r.count < 1) return warn("W_BAD_COUNT", i);
    const day = (records[r.date] ??= {});
    day[r.habitId] = (day[r.habitId] ?? 0) + r.count;
  });
  return { ...d, version: 4, habits, records };
}

const STEPS = { 1: from1, 2: from2, 3: from3 };

function checkShape(d, version) {
  const ok =
    version === 1 ? Array.isArray(d.habits) && isObj(d.log) : version === 4 ? isObj(d.habits) && isObj(d.records) : Array.isArray(d.habits) && Array.isArray(d.records);
  if (!ok) fail("E_SHAPE");
}

export function migrate(raw) {
  let d;
  try {
    d = JSON.parse(raw);
  } catch {
    fail("E_PARSE");
  }
  if (!isObj(d)) fail("E_SHAPE");
  let version = 1;
  if (Object.hasOwn(d, "version")) {
    version = d.version;
    if (!Number.isInteger(version) || version < 2) fail("E_VERSION");
    if (version > 4) fail("E_FUTURE");
  }
  checkShape(d, version);
  const warnings = [];
  for (; version < 4; version++) {
    d = STEPS[version](d, (code, detail) => warnings.push({ step: version, code, detail }));
  }
  return { data: d, warnings };
}
