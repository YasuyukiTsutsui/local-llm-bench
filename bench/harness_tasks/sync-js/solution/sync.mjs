const str = v => typeof v === 'string' && v !== '';
const posInt = v => Number.isInteger(v) && v > 0;
const newer = (a, b) => a.ts > b.ts || (a.ts === b.ts && a.replica > b.replica);
const clone = v => JSON.parse(JSON.stringify(v));

function check(op) {
  const ok = op && str(op.replica) && posInt(op.seq) && posInt(op.ts) && str(op.key)
    && (op.type === 'delete'
      || (op.type === 'set' && str(op.field) && op.value !== undefined && typeof op.value !== 'function')
      || (op.type === 'inc' && str(op.field) && Number.isFinite(op.n)));
  if (!ok) throw new TypeError('invalid op');
}

export class Replica {
  #ops = new Map();
  #byKey = new Map();
  #clock = 0;
  #seq = 0;

  constructor(id) {
    if (!str(id)) throw new TypeError('invalid id');
    this.id = id;
  }

  set(key, field, value) { return this.#local({ type: 'set', key, field, value }); }
  inc(key, field, n) { return this.#local({ type: 'inc', key, field, n }); }
  delete(key) { return this.#local({ type: 'delete', key }); }

  #local(body) {
    const op = { replica: this.id, seq: this.#seq + 1, ts: this.#clock + 1, ...body };
    check(op);
    this.apply(op);
    return clone(op);
  }

  apply(input) {
    const list = Array.isArray(input) ? input : [input];
    list.forEach(check);
    const before = new Map();
    let applied = 0;
    for (const raw of list) {
      const id = JSON.stringify([raw.replica, raw.seq]);
      if (this.#ops.has(id)) continue;
      const op = clone(raw);
      if (!before.has(op.key)) before.set(op.key, JSON.stringify(this.#sorted(op.key)));
      this.#ops.set(id, op);
      if (!this.#byKey.has(op.key)) this.#byKey.set(op.key, []);
      this.#byKey.get(op.key).push(op);
      this.#clock = Math.max(this.#clock, op.ts);
      if (op.replica === this.id) this.#seq = Math.max(this.#seq, op.seq);
      applied++;
    }
    const changed = [...before].filter(([k, v]) => JSON.stringify(this.#sorted(k)) !== v).map(([k]) => k).sort();
    return { applied, changed };
  }

  #sorted(key) {
    const v = this.get(key);
    return v && Object.entries(v).sort(([a], [b]) => (a < b ? -1 : 1));
  }

  get(key) {
    const ops = this.#byKey.get(key) ?? [];
    const del = ops.filter(o => o.type === 'delete').reduce((a, o) => (!a || newer(o, a) ? o : a), null);
    const live = ops.filter(o => o.type !== 'delete' && (!del || newer(o, del)));
    const out = new Map();
    for (const field of new Set(live.map(o => o.field))) {
      const mine = live.filter(o => o.field === field);
      const set = mine.filter(o => o.type === 'set').reduce((a, o) => (!a || newer(o, a) ? o : a), null);
      const incs = mine.filter(o => o.type === 'inc' && (!set || newer(o, set)));
      let value = set ? set.value : 0;
      if (incs.length) value = incs.reduce((a, o) => a + o.n, typeof value === 'number' ? value : 0);
      out.set(field, clone(value));
    }
    return out.size ? Object.fromEntries(out) : null;
  }

  keys() { return [...this.#byKey.keys()].filter(k => this.get(k) !== null).sort(); }

  version() {
    const have = new Map();
    for (const o of this.#ops.values()) {
      if (!have.has(o.replica)) have.set(o.replica, new Set());
      have.get(o.replica).add(o.seq);
    }
    const out = [];
    for (const [r, s] of have) {
      let n = 0;
      while (s.has(n + 1)) n++;
      if (n) out.push([r, n]);
    }
    return Object.fromEntries(out);
  }

  since(vv = {}) {
    return [...this.#ops.values()]
      .filter(o => o.seq > (Object.hasOwn(vv, o.replica) ? vv[o.replica] : 0))
      .sort((a, b) => (newer(a, b) ? 1 : -1))
      .map(clone);
  }

  toJSON() { return { id: this.id, ops: this.since() }; }

  static fromJSON(data) {
    const r = new Replica(data.id);
    r.apply(data.ops);
    return r;
  }
}
