const checks = [];
const check = (name, fn) => checks.push([name, fn]);
const ok = (c, m) => { if (!c) throw new Error(m); };
const norm = v => JSON.stringify(v, (k, x) => (x && typeof x === 'object' && !Array.isArray(x) ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => (a < b ? -1 : 1))) : x));
const eq = (a, b, m) => ok(norm(a) === norm(b), `${m}: 期待 ${norm(b)} / 実際 ${norm(a)}`);
const throwsType = (fn, m) => { try { fn(); } catch (e) { ok(e instanceof TypeError, `${m}: TypeError でない`); return; } throw new Error(`${m}: 例外が出ない`); };
let Replica;
const R = id => new Replica(id);
const op = (replica, seq, ts, type, key, rest = {}) => ({ replica, seq, ts, type, key, ...rest });
const S = (r, seq, ts, key, field, value) => op(r, seq, ts, 'set', key, { field, value });
const I = (r, seq, ts, key, field, n) => op(r, seq, ts, 'inc', key, { field, n });
const X = (r, seq, ts, key) => op(r, seq, ts, 'delete', key);
const perms = a => (a.length <= 1 ? [a] : a.flatMap((x, i) => perms([...a.slice(0, i), ...a.slice(i + 1)]).map(p => [x, ...p])));
function every(ops, key, want, m) {
  for (const p of perms(ops)) {
    const r = R('z');
    for (const o of p) r.apply(o);
    eq(r.get(key), want, `${m} (順 ${p.map(o => o.replica + o.seq).join(',')})`);
  }
}

check('操作の形と時計', () => {
  const a = R('a');
  eq(a.set('k', 'f', 1), S('a', 1, 1, 'k', 'f', 1), 'set');
  eq(a.inc('k', 'f', 2), I('a', 2, 2, 'k', 'f', 2), 'inc');
  eq(a.delete('k'), X('a', 3, 3, 'k'), 'delete');
  a.apply(S('b', 1, 10, 'j', 'f', 0)); eq(a.set('k', 'f', 1).ts, 11, '受け取った後');
  a.apply(S('b', 2, 2, 'j', 'g', 0)); eq(a.set('k', 'f', 1).ts, 12, '古い ts では戻らない');
});
check('新しい set が勝つ(同じ ts は replica)', () => {
  every([S('a', 1, 5, 'k', 'f', 'A'), S('b', 1, 5, 'k', 'f', 'B'), S('c', 1, 4, 'k', 'f', 'C')], 'k', { f: 'B' }, '競合');
});
check('項目ごとに別々に決まる', () => {
  every([S('a', 1, 1, 'k', 'x', 1), S('b', 1, 2, 'k', 'y', 2), S('a', 2, 3, 'k', 'x', 3)], 'k', { x: 3, y: 2 }, '項目');
});
check('delete より古いものは後から届いても無効', () => {
  every([S('a', 1, 1, 'k', 'x', 1), X('b', 1, 3, 'k'), S('a', 2, 2, 'k', 'y', 2)], 'k', null, '削除');
});
check('delete より新しい set で項目だけ復活する', () => {
  every([S('a', 1, 1, 'k', 'x', 1), S('a', 2, 2, 'k', 'y', 2), X('b', 1, 3, 'k'), S('c', 1, 4, 'k', 'y', 9)], 'k', { y: 9 }, '復活');
});
check('delete と同じ ts は replica で決める', () => {
  every([X('b', 1, 3, 'k'), S('a', 1, 3, 'k', 'x', 1), S('c', 1, 3, 'k', 'y', 2)], 'k', { y: 2 }, '同じ ts');
});
check('inc は set に足す', () => {
  every([S('a', 1, 2, 'k', 'n', 10), I('b', 1, 3, 'k', 'n', 5), I('c', 1, 4, 'k', 'n', -2), I('d', 1, 1, 'k', 'n', 100)], 'k', { n: 13 }, 'inc');
});
check('set なし・数でない値への inc', () => {
  every([I('a', 1, 1, 'k', 'n', 2), I('b', 1, 1, 'k', 'n', 3)], 'k', { n: 5 }, 'inc だけ');
  every([S('a', 1, 1, 'k', 's', 'abc'), I('b', 1, 2, 'k', 's', 4)], 'k', { s: 4 }, '文字列に inc');
  every([S('a', 1, 2, 'k', 's', 'abc'), I('b', 1, 1, 'k', 's', 4)], 'k', { s: 'abc' }, '古い inc');
});
check('delete をまたぐ inc', () => {
  every([S('a', 1, 1, 'k', 'n', 10), I('a', 2, 2, 'k', 'n', 1), X('b', 1, 3, 'k'), I('c', 1, 4, 'k', 'n', 7)], 'k', { n: 7 }, '削除後の inc');
});
check('冪等と applied', () => {
  const r = R('z'), o = I('a', 1, 1, 'k', 'n', 2);
  eq(r.apply(o).applied, 1, '1回目'); eq(r.apply(o), { applied: 0, changed: [] }, '2回目'); eq(r.apply([o, o, I('a', 2, 2, 'k', 'n', 1), I('a', 2, 2, 'k', 'n', 1)]).applied, 1, '配列内の重複'); eq(r.get('k'), { n: 3 }, '値');
});
check('changed は結果が変わったキーだけ', () => {
  const r = R('z');
  eq(r.apply([S('a', 1, 5, 'b', 'f', 1), S('a', 2, 6, 'a', 'f', 1)]).changed, ['a', 'b'], '新規');
  eq(r.apply(S('c', 1, 1, 'b', 'f', 2)), { applied: 1, changed: [] }, '古い set');
  eq(r.apply(S('c', 2, 9, 'a', 'f', 1)).changed, [], '同じ値');
  eq(r.apply([X('c', 3, 10, 'x'), S('c', 4, 11, 'y', 'f', 1), X('c', 5, 12, 'y')]).changed, [], '結果が変わらない');
  eq(r.apply(X('c', 6, 13, 'b')).changed, ['b'], '削除');
});
check('keys', () => {
  const r = R('a'); r.set('b', 'f', 1); r.set('a', 'f', null); r.set('c', 'f', 1); r.delete('c'); r.delete('nothing');
  eq(r.keys(), ['a', 'b'], 'keys'); eq(r.get('a'), { f: null }, 'null の値'); eq(r.get('nothing'), null, '無いキー'); eq(r.get('unknown'), null, '未知');
});
check('version は抜けなく持つところまで', () => {
  const r = R('z'); eq(r.version(), {}, '空');
  r.apply([S('a', 2, 2, 'k', 'f', 1), S('a', 3, 3, 'k', 'f', 1), S('b', 1, 1, 'k', 'f', 1)]); eq(r.version(), { b: 1 }, '抜けあり');
  r.apply(S('a', 1, 1, 'k', 'f', 1)); eq(r.version(), { a: 3, b: 1 }, '埋まった');
});
check('since の中身と順', () => {
  const r = R('z');
  r.apply([S('b', 1, 4, 'k', 'f', 1), S('a', 3, 5, 'k', 'f', 1), S('a', 1, 4, 'k', 'f', 1), S('c', 1, 1, 'k', 'f', 1)]);
  const ids = l => l.map(o => o.replica + o.seq);
  eq(ids(r.since()), ['c1', 'a1', 'b1', 'a3'], '全部'); eq(ids(r.since({ a: 1, c: 5 })), ['b1', 'a3'], '差分'); eq(ids(r.since(r.version())), ['a3'], '抜けの先は再送');
});
check('同期して収束する', () => {
  let seed = 7; const rnd = n => (seed = (seed * 48271) % 2147483647) % n;
  const reps = ['a', 'b', 'c'].map(R);
  for (let i = 0; i < 400; i++) {
    const r = reps[rnd(3)], key = 'k' + rnd(4), f = 'f' + rnd(3), t = rnd(10);
    if (t < 3) r.set(key, f, rnd(50)); else if (t < 5) r.inc(key, f, rnd(9) - 4); else if (t < 6) r.delete(key);
    else { const other = reps[rnd(3)]; const d = r.since(other.version()); other.apply(d.filter(() => rnd(3) > 0).reverse()); }
  }
  for (let n = 0; n < 2; n++) for (const x of reps) for (const y of reps) y.apply(x.since(y.version()));
  const state = r => ({ keys: r.keys(), values: r.keys().map(k => r.get(k)), v: r.version() });
  eq(state(reps[1]), state(reps[0]), 'b'); eq(state(reps[2]), state(reps[0]), 'c');
  const fresh = R('d'); fresh.apply([...reps[0].since()].reverse()); eq(state(fresh), state(reps[0]), '新しい端末');
});
check('保存と復元', () => {
  const a = R('a'); a.set('k', 'f', { x: [1] }); a.inc('k', 'n', 2); a.delete('j'); a.apply(S('b', 2, 20, 'k', 'g', 1));
  const b = Replica.fromJSON(JSON.parse(JSON.stringify(a)));
  eq(b.id, 'a', 'id'); eq(b.get('k'), a.get('k'), '値'); eq(b.version(), a.version(), 'version'); eq(b.since(), a.since(), 'since');
  eq(b.set('k', 'f', 1), S('a', 4, 21, 'k', 'f', 1), '続きの番号');
});
check('自分の過去の操作を受け取った後の番号', () => {
  const a = R('a'); a.apply([S('a', 5, 9, 'k', 'f', 1), S('a', 2, 3, 'k', 'f', 1)]); const o = a.set('k', 'f', 2); eq([o.seq, o.ts], [6, 10], '番号'); eq(a.get('k'), { f: 2 }, '値');
});
check('不正な入力', () => {
  const a = R('a');
  throwsType(() => a.set('', 'f', 1), 'key'); throwsType(() => a.set('k', '', 1), 'field'); throwsType(() => a.set('k', 'f', undefined), 'value'); throwsType(() => a.inc('k', 'f', NaN), 'n'); throwsType(() => a.inc('k', 'f', '1'), 'n 文字列');
  eq(a.set('k', 'f', 1).seq, 1, '失敗で番号が進んだ');
  for (const bad of [S('', 1, 1, 'k', 'f', 1), S('b', 0, 1, 'k', 'f', 1), S('b', 1, 1.5, 'k', 'f', 1), op('b', 1, 1, 'mul', 'k'), I('b', 1, 1, 'k', 'f', Infinity), null]) {
    throwsType(() => a.apply([S('c', 1, 50, 'q', 'f', 1), bad]), norm(bad));
  }
  eq(a.get('q'), null, '一部が取り込まれた'); eq(a.version(), { a: 1 }, 'version'); eq(a.set('k', 'f', 1).ts, 2, '時計が進んだ');
});
check('値を共有しない', () => {
  const a = R('a'), v = { list: [1] };
  const made = a.set('k', 'f', v); v.list.push(2); made.value.list.push(3); a.get('k').f.list.push(4); a.since()[0].value.list.push(5); a.toJSON();
  eq(a.get('k'), { f: { list: [1] } }, '自分の操作');
  const o = S('b', 1, 9, 'j', 'f', { n: 1 }); a.apply(o); o.value.n = 2; o.key = 'zz'; eq(a.get('j'), { f: { n: 1 } }, '受け取った操作');
});

const out = [];
let loadError = null;
try { ({ Replica } = await import('/w/sync.mjs')); ok(typeof Replica === 'function', 'Replica がない'); } catch (e) { loadError = e; }
for (const [name, fn] of checks) {
  try { if (loadError) throw loadError; await fn(); out.push(`CHECK ok ${name}`); }
  catch (e) { out.push(`CHECK ng ${name}: ${String(e?.message ?? e).split('\n')[0].slice(0, 160)}`); }
}
const good = out.every(l => l.startsWith('CHECK ok'));
console.log(out.join('\n'));
console.log(good ? 'ALL_OK' : 'SOME_NG');
process.exit(good ? 0 : 1);
