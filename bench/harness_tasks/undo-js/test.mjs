const checks = [];
const check = (name, fn) => checks.push([name, fn]);
const ok = (c, m) => { if (!c) throw new Error(m); };
const eq = (a, b, m) => ok(JSON.stringify(a) === JSON.stringify(b), `${m}: 期待 ${JSON.stringify(b)} / 実際 ${JSON.stringify(a)}`);
let Editor, clock;
const E = (o = {}) => new Editor({ now: () => clock, ...o });
const texts = e => e.blocks.map(b => b.text);
const sel = e => e.selection && [e.selection.blockId, e.selection.offset];
const type = (e, id, s, at = e.blocks.find(b => b.id === id).text.length) => { for (const c of s) e.insertText(id, at++, c); };
const events = e => { const list = []; e.on('change', x => list.push(x.type)); return list; };
const throws = (fn, cls, m) => { try { fn(); } catch (err) { ok(err instanceof cls, `${m}: 例外の種類 ${err?.constructor?.name}`); return err; } throw new Error(`${m}: 例外が出ない`); };

check('基本の取り消しとやり直し', () => {
  const e = E(); ok(!e.canUndo() && !e.canRedo() && e.undo() === false && e.redo() === false, '最初');
  const a = e.addBlock(0, 'hello'); e.insertText(a, 5, ' world'); e.deleteText(a, 0, 6);
  eq(e.undo(), true, 'undo'); eq(texts(e), ['hello world'], '1'); eq(sel(e), [a, 11], '選択1');
  e.undo(); eq(texts(e), ['hello'], '2'); eq(sel(e), [a, 0], '選択2'); e.undo(); eq(texts(e), [], '3'); eq(e.selection, null, '選択3'); ok(!e.canUndo() && e.canRedo(), 'can');
  e.redo(); e.redo(); eq(texts(e), ['hello world'], 'redo'); eq(sel(e), [a, 11], 'redo の選択');
});
check('削除と移動は同じ id と位置で戻る', () => {
  const e = E(); const [a, b, c] = ['a', 'b', 'c'].map((t, i) => e.addBlock(i, t));
  e.setSelection(b, 1); e.removeBlock(b); eq(sel(e), [a, 1], '削除後'); e.undo(); eq(e.blocks.map(x => x.id), [a, b, c], '戻り'); eq(sel(e), [b, 1], '選択');
  e.moveBlock(c, 0); e.undo(); eq(texts(e), ['a', 'b', 'c'], '移動'); e.redo(); eq(texts(e), ['c', 'a', 'b'], 'やり直し');
  e.undo(); e.undo(); const d = e.addBlock(0, 'd'); ok(![a, b, c].includes(d), 'id の再利用');
});
check('数えない呼び出し', () => {
  clock = 0; const e = E(); const a = e.addBlock(0, 'ab'); e.undo(); e.redo(); const ev = events(e);
  eq(e.insertText(a, 0, ''), false, '空'); eq(e.deleteText(a, 0, 0), false, '0'); eq(e.moveBlock(a, 0), false, '移動なし');
  throws(() => e.insertText(a, 9, 'x'), RangeError, '範囲外'); throws(() => e.addBlock(5, 'x'), RangeError, 'index'); throws(() => e.removeBlock('nope'), RangeError, 'id');
  eq(ev, [], 'イベント'); e.undo(); eq(texts(e), [], '単位が増えた');
});
check('続けて打った文字はまとまる', () => {
  clock = 0; const e = E(); const a = e.addBlock(0, ''); type(e, a, 'abc'); eq(sel(e), [a, 3], '選択');
  e.undo(); eq(texts(e), [''], 'まとめて戻る'); eq(sel(e), [a, 0], '選択'); e.redo(); eq(texts(e), ['abc'], 'redo'); eq(sel(e), [a, 3], 'redo の選択');
});
check('時間の境目', () => {
  clock = 0; const e = E(); const a = e.addBlock(0, ''); e.insertText(a, 0, 'a'); clock = 1000; e.insertText(a, 1, 'b'); clock = 2000; e.insertText(a, 2, 'c'); clock = 3001; e.insertText(a, 3, 'd');
  e.undo(); eq(texts(e), ['abc'], '1001 は別'); e.undo(); eq(texts(e), [''], '最後の文字から数える');
});
check('離れた位置・別ブロック・複数文字はまとめない', () => {
  clock = 0; const e = E(); const a = e.addBlock(0, ''); const b = e.addBlock(1, 'z');
  e.insertText(a, 0, 'a'); e.insertText(a, 0, 'b'); e.undo(); eq(texts(e), ['a', 'z'], '前に入れた');
  e.insertText(b, 1, 'c'); e.undo(); eq(texts(e), ['a', 'z'], '別ブロック');
  e.insertText(a, 1, 'x'); e.insertText(a, 2, 'yz'); e.insertText(a, 4, 'w'); e.undo(); eq(texts(e), ['axyz', 'z'], '複数文字の後'); e.undo(); eq(texts(e), ['ax', 'z'], '複数文字'); e.undo(); eq(texts(e), ['a', 'z'], '1文字');
});
check('ほかの操作で区切れる', () => {
  clock = 0;
  for (const [name, between] of [['setSelection', (e, a) => e.setSelection(a, 1)], ['markSaved', e => e.markSaved()], ['transaction', e => e.transaction(() => {})], ['別の編集', (e, a) => e.addBlock(1, '')], ['undo+redo', e => { e.undo(); e.redo(); }]]) {
    const e = E(); const a = e.addBlock(0, ''); e.insertText(a, 0, 'a'); between(e, a); e.insertText(a, 1, 'b'); e.undo(); eq(texts(e)[0], 'a', name);
  }
});
check('数えない呼び出しでは区切れない', () => {
  clock = 0; const e = E(); const a = e.addBlock(0, ''); e.insertText(a, 0, 'a');
  e.insertText(a, 1, ''); e.deleteText(a, 0, 0); eq(e.redo(), false, 'redo'); throws(() => e.setSelection(a, 9), RangeError, 'setSelection'); throws(() => e.insertText(a, 9, 'q'), RangeError, 'insert');
  e.insertText(a, 1, 'b'); e.undo(); eq(texts(e), [''], 'まとまる');
});
check('空白で単語が区切れる', () => {
  clock = 0; const e = E(); const a = e.addBlock(0, ''); type(e, a, 'ab  cd e');
  e.undo(); eq(texts(e), ['ab  cd '], '1'); e.undo(); eq(texts(e), ['ab  '], '2'); e.undo(); eq(texts(e), [''], '3'); e.redo(); eq(texts(e), ['ab  '], 'redo');
});
check('transaction は1単位とイベント1回', () => {
  const e = E(); const a = e.addBlock(0, 'x'); const ev = events(e);
  const r = e.transaction(() => { e.insertText(a, 1, 'y'); const b = e.addBlock(1, 'z'); e.transaction(() => e.insertText(b, 1, 'w')); return 42; });
  eq(r, 42, '戻り値'); eq(ev, ['transaction'], 'イベント'); e.undo(); eq(texts(e), ['x'], 'undo'); eq(sel(e), [a, 0], '選択'); e.redo(); eq(texts(e), ['xy', 'zw'], 'redo'); eq(e.selection.offset, 2, 'redo の選択');
});
check('transaction の例外は全部戻す', () => {
  const e = E(); const a = e.addBlock(0, 'x'); e.addBlock(1, 'k'); e.undo(); e.setSelection(a, 1); const ev = events(e); const boom = new Error('boom');
  const got = throws(() => e.transaction(() => { e.insertText(a, 0, '1'); e.removeBlock(a); throw boom; }), Error, '投げ直し');
  ok(got === boom, '同じ例外'); eq(texts(e), ['x'], '文書'); eq(sel(e), [a, 1], '選択'); eq(ev, [], 'イベント'); eq(e.redoBranches(), 1, '枝'); e.undo(); eq(texts(e), [], '単位が増えた');
});
check('内側の例外を捕まえる', () => {
  const e = E(); const a = e.addBlock(0, ''); const ev = events(e);
  e.transaction(() => {
    e.insertText(a, 0, 'A');
    try { e.transaction(() => { e.insertText(a, 1, 'B'); e.addBlock(1, 'n'); throw new Error('in'); }); } catch { /* 続ける */ }
    e.insertText(a, 1, 'C');
  });
  eq(texts(e), ['AC'], '内側だけ戻る'); eq(ev, ['transaction'], 'イベント'); e.undo(); eq(texts(e), [''], 'undo');
});
check('変化のない transaction', () => {
  const e = E(); const a = e.addBlock(0, 'x'); e.addBlock(1, 'y'); e.undo(); const ev = events(e);
  e.transaction(() => { e.insertText(a, 1, 'q'); e.deleteText(a, 1, 1); });
  eq(ev, [], 'イベント'); eq(e.redoBranches(), 1, 'やり直しの先'); eq(e.redo(), true, 'redo'); eq(texts(e), ['x', 'y'], '中身');
});
check('transaction の中で禁止の呼び出し', () => {
  const e = E(); e.addBlock(0, 'x');
  for (const f of ['undo', 'redo', 'markSaved']) throws(() => e.transaction(() => e[f]()), Error, f);
  eq(texts(e), ['x'], '中身'); e.addBlock(1, 'y'); eq(e.undo(), true, 'その後も使える'); eq(texts(e), ['x'], '後');
});
check('枝を残してやり直す', () => {
  const e = E(); const a = e.addBlock(0, ''); e.insertText(a, 0, 'one'); e.undo(); e.insertText(a, 0, 'two'); e.undo(); e.insertText(a, 0, 'three'); e.undo();
  eq(e.redoBranches(), 3, '枝の数'); e.redo(); eq(texts(e), ['three'], '最新'); e.undo(); eq(e.redo(0), true, 'redo(0)'); eq(texts(e), ['one'], '0番'); e.undo(); e.redo(); eq(texts(e), ['one'], '最後に進んだ枝');
  e.undo(); e.redo(1); eq(texts(e), ['two'], '1番'); e.undo(); eq(e.redo(3), false, '範囲外'); eq(e.redo(-1), false, '負'); eq(texts(e), [''], '変わらない'); e.redo(); eq(texts(e), ['two'], '範囲外は影響しない');
});
check('上限', () => {
  const e = E({ limit: 3 }); for (let i = 0; i < 6; i++) e.addBlock(i, String(i));
  let n = 0; while (e.undo() && n < 10) n++; eq(n, 3, '回数'); eq(texts(e), ['0', '1', '2'], '残り'); e.redo(); e.redo(); e.redo(); eq(e.blocks.length, 6, 'redo');
  clock = 0; const f = E({ limit: 2 }); const a = f.addBlock(0, ''); type(f, a, 'abcdef'); f.undo(); eq(texts(f), [''], '合体は1単位'); eq(f.undo(), true, '追加も残る');
});
check('上限で別の枝も捨てる', () => {
  const e = E({ limit: 2 }); e.addBlock(0, 'r'); e.undo(); e.addBlock(0, 'a'); e.addBlock(1, 'b'); e.addBlock(2, 'c');
  e.undo(); e.undo(); eq(e.undo(), false, '回数'); eq(texts(e), ['a'], '底'); eq(e.redoBranches(), 1, '底の枝'); e.redo(); e.redo(); eq(texts(e), ['a', 'b', 'c'], 'redo');
});
check('保存の印', () => {
  clock = 0; const e = E(); eq(e.isDirty(), false, '最初'); const a = e.addBlock(0, ''); eq(e.isDirty(), true, '編集'); e.undo(); eq(e.isDirty(), false, 'undo'); e.redo();
  type(e, a, 'ab'); e.markSaved(); eq(e.isDirty(), false, '保存'); type(e, a, 'c'); eq(e.isDirty(), true, '続き'); e.undo(); eq(e.isDirty(), false, '保存へ戻る'); eq(texts(e), ['ab'], '中身');
  e.undo(); eq(e.isDirty(), true, '手前'); e.insertText(a, 0, 'ab'); eq(e.isDirty(), true, '別の枝の同じ文章'); e.undo(); e.redo(0); eq(e.isDirty(), false, '元の枝');
});
check('保存した状態が捨てられる', () => {
  const e = E({ limit: 1 }); e.addBlock(0, 'a'); e.markSaved(); e.addBlock(1, 'b'); eq(e.isDirty(), true, '1'); e.addBlock(2, 'c'); e.undo(); eq(e.undo(), false, '底'); eq(e.isDirty(), true, '捨てた');
  e.markSaved(); eq(e.isDirty(), false, '保存し直し');
});
check('イベントの時点で新しい状態', () => {
  const e = E(); e.addBlock(0, 'a'); const seen = []; e.on('change', x => seen.push([x.type, e.blocks.length, e.canUndo(), e.canRedo(), e.isDirty()]));
  e.undo(); e.redo(); eq(e.redo(), false, 'redo'); e.addBlock(1, 'b'); eq(seen, [['undo', 0, false, true, false], ['redo', 1, true, false, true], ['addBlock', 2, true, false, true]], 'イベント');
});

const out = [];
let loadError = null;
try { ({ Editor } = await import('/w/editor.mjs')); ok(typeof Editor === 'function', 'Editor がない'); } catch (e) { loadError = e; }
for (const [name, fn] of checks) {
  try { clock = 0; if (loadError) throw loadError; await fn(); out.push(`CHECK ok ${name}`); }
  catch (e) { out.push(`CHECK ng ${name}: ${String(e?.message ?? e).split('\n')[0].slice(0, 160)}`); }
}
const good = out.every(l => l.startsWith('CHECK ok'));
console.log(out.join('\n'));
console.log(good ? 'ALL_OK' : 'SOME_NG');
process.exit(good ? 0 : 1);
