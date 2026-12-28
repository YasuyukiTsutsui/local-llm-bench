const { createRequire } = require('module');
const { chromium } = createRequire('/usr/local/lib/node_modules/@playwright/cli/package.json')('playwright');
const URL0 = 'file:///w/index.html';
const checks = [];
const check = (name, fn) => checks.push([name, fn]);
const ok = (c, m) => { if (!c) throw new Error(m); };
const eq = (a, b, m) => ok(JSON.stringify(a) === JSON.stringify(b), `${m}: 期待 ${JSON.stringify(b)} / 実際 ${JSON.stringify(a)}`);
const text = async (page, sel) => ((await page.locator(sel).first().textContent()) || '').trim();
const texts = async (page, sel) => (await page.locator(sel).allTextContents()).map(s => s.trim());
async function main() {
  const out = [];
  let browser, fatal;
  try { browser = await chromium.launch({ args: ['--no-sandbox'] }); } catch (e) { fatal = e; }
  const end = Date.now() + 70000;
  for (const [name, fn] of checks) {
    let ctx, timer;
    try {
      if (fatal) throw fatal;
      if (Date.now() > end) throw new Error('全体の時間切れ');
      ctx = await browser.newContext({ locale: 'ja-JP', timezoneId: 'Asia/Tokyo' });
      const page = await ctx.newPage();
      page.setDefaultTimeout(1500);
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      page.on('dialog', d => d.dismiss().catch(() => {}));
      await page.clock.setFixedTime(new Date('2026-05-15T12:00:00+09:00'));
      await Promise.race([
        (async () => { await page.goto(URL0); await fn(page); ok(!errors.length, 'JavaScript のエラー: ' + errors[0]); })(),
        new Promise((_, rej) => { timer = setTimeout(() => rej(new Error('時間切れ')), 8000); }),
      ]);
      out.push(`CHECK ok ${name}`);
    } catch (e) {
      out.push(`CHECK ng ${name}: ${String(e.message || e).split('\n')[0].slice(0, 160)}`);
    } finally {
      clearTimeout(timer);
      if (ctx) await ctx.close().catch(() => {});
    }
  }
  const good = out.every(l => l.startsWith('CHECK ok'));
  console.log(out.join('\n'));
  console.log(good ? 'ALL_OK' : 'SOME_NG');
  process.exit(good ? 0 : 1);
}

async function add(page, title, tag = '') { await page.fill('#title', title); await page.fill('#tag', tag); await page.click('#add'); }
async function adds(page, ...names) { for (const n of names) await add(page, n); }
const card = (page, t) => page.locator('li[data-id]').filter({ has: page.locator('.title', { hasText: new RegExp('^\\s*' + t + '\\s*$') }) });
const press = (page, t, b) => card(page, t).locator('.' + b).click();
async function go(page, t, ...bs) { for (const b of bs) await press(page, t, b); }
const col = (page, c) => texts(page, `#col-${c} li .title`);
const shown = (page, c) => page.$$eval(`#col-${c} li`, es => es.filter(e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden').map(e => e.querySelector('.title').textContent.trim()));
const off = (page, t, b) => card(page, t).locator('.' + b).isDisabled();
const count = (page, c) => text(page, '#count-' + c);
async function limits(page, doing, review) { await page.fill('#limit-doing', doing); await page.fill('#limit-review', review); await page.click('#save-limits'); }

check('追加と初期状態', async page => {
  eq([await page.inputValue('#limit-doing'), await page.inputValue('#limit-review')], ['2', '3'], '上限の初期値');
  ok(await page.isDisabled('#undo') && await page.isDisabled('#redo') && await page.isDisabled('#clear-done'), '最初に押せるボタンがある');
  await add(page, ' a ', ' x '); await add(page, 'b');
  eq(await col(page, 'todo'), ['a', 'b'], 'todo'); eq(await text(page, '#col-todo li .tag'), 'x', 'タグ'); eq(await page.inputValue('#title') + await page.inputValue('#tag'), '', '欄');
  eq([await count(page, 'todo'), await count(page, 'doing'), await count(page, 'review'), await count(page, 'done')], ['2', '0/2', '0/3', '0'], '枚数');
});
check('空のタイトル', async page => {
  await add(page, '   ', 't'); eq(await page.locator('li[data-id]').count(), 0, '枚数'); ok(await text(page, '#error'), 'エラー'); ok(await page.isDisabled('#undo'), '履歴に入った');
  await add(page, 'a'); eq(await text(page, '#error'), '', 'エラーが残る');
});
check('左右の移動は一番下へ', async page => {
  await adds(page, 'a', 'b', 'c'); ok(await off(page, 'a', 'left'), 'todo の left');
  await go(page, 'b', 'right'); await go(page, 'a', 'right'); eq(await col(page, 'doing'), ['b', 'a'], 'doing'); eq(await col(page, 'todo'), ['c'], 'todo');
  await go(page, 'b', 'left'); eq(await col(page, 'todo'), ['c', 'b'], '戻り');
});
check('上下の入れ替え', async page => {
  await adds(page, 'a', 'b', 'c'); ok(await off(page, 'a', 'up'), 'up'); ok(await off(page, 'c', 'down'), 'down');
  await go(page, 'c', 'up', 'up'); eq(await col(page, 'todo'), ['c', 'a', 'b'], '上へ'); await go(page, 'c', 'down'); eq(await col(page, 'todo'), ['a', 'c', 'b'], '下へ');
});
check('上限で移せない', async page => {
  await adds(page, 'a', 'b', 'c'); await go(page, 'a', 'right'); await go(page, 'b', 'right'); await go(page, 'c', 'right');
  eq(await col(page, 'doing'), ['a', 'b'], 'doing'); eq(await col(page, 'todo'), ['c'], 'todo'); ok(await text(page, '#error'), 'エラー'); eq(await count(page, 'doing'), '2/2', '枚数');
  await limits(page, '2', '1'); await go(page, 'a', 'right'); await go(page, 'b', 'right'); eq(await col(page, 'review'), ['a'], 'review'); eq(await col(page, 'doing'), ['b'], 'doing2');
});
check('右からの移動も上限を守る', async page => {
  await adds(page, 'a', 'b'); await go(page, 'a', 'right', 'right'); await limits(page, '1', '3'); await go(page, 'b', 'right'); await go(page, 'a', 'left');
  eq(await col(page, 'review'), ['a'], 'review'); eq(await col(page, 'doing'), ['b'], 'doing');
});
check('上限を下げる', async page => {
  await adds(page, 'a', 'b'); await go(page, 'a', 'right'); await go(page, 'b', 'right'); await limits(page, '1', '');
  eq(await col(page, 'doing'), ['a', 'b'], 'カードは残る'); eq(await count(page, 'doing'), '2/1', '枚数'); eq(await page.getAttribute('#col-doing', 'data-over'), 'true', 'over');
  eq(await count(page, 'review'), '0', '上限なし'); await go(page, 'a', 'right'); eq(await count(page, 'doing'), '1/1', '出すのは可'); eq(await page.getAttribute('#col-doing', 'data-over'), 'false', 'over 解除');
});
check('不正な上限はどちらも保存しない', async page => {
  for (const bad of ['0', '-1', '1.5', 'a']) {
    await limits(page, '5', bad); ok(await text(page, '#error'), 'エラー ' + bad); eq(await count(page, 'doing'), '0/2', '保存された ' + bad);
  }
  ok(await page.isDisabled('#undo'), '履歴に入った');
});
check('done の日付', async page => {
  await adds(page, 'a', 'b'); await go(page, 'a', 'right', 'right', 'right');
  eq(await text(page, '#col-done .done-date'), '2026-05-15', '日付');
  await page.clock.setFixedTime(new Date('2026-05-20T09:00:00+09:00'));
  await go(page, 'b', 'right', 'right', 'right'); await go(page, 'b', 'up'); eq(await texts(page, '#col-done .done-date'), ['2026-05-20', '2026-05-15'], '並べ替え');
  await go(page, 'a', 'left'); eq(await page.locator('#col-review .done-date').count(), 0, 'done の外'); await go(page, 'a', 'right'); eq(await texts(page, '#col-done .done-date'), ['2026-05-20', '2026-05-20'], '入れ直し');
});
check('完了の一括削除と取り消し', async page => {
  await adds(page, 'a', 'b', 'c'); for (const n of ['a', 'b']) await go(page, n, 'right', 'right', 'right');
  await page.click('#clear-done'); eq(await col(page, 'done'), [], '削除'); ok(await page.isDisabled('#clear-done'), 'disabled');
  await page.click('#undo'); eq(await col(page, 'done'), ['a', 'b'], '1回で戻る'); eq(await texts(page, '#col-done .done-date'), ['2026-05-15', '2026-05-15'], '日付');
});
check('絞り込みと枚数', async page => {
  await add(page, 'Buy Milk', 'home'); await add(page, 'report', 'Work'); await add(page, 'mail', '');
  await page.fill('#filter', 'WORK'); eq(await shown(page, 'todo'), ['report'], 'タグで'); eq(await count(page, 'todo'), '3', '枚数');
  await page.fill('#filter', 'mil'); eq(await shown(page, 'todo'), ['Buy Milk'], 'タイトルで'); await add(page, 'zzz'); eq(await shown(page, 'todo'), ['Buy Milk'], '追加したものも隠れる');
  await page.fill('#filter', ''); eq((await shown(page, 'todo')).length, 4, '全部');
});
check('絞り込み中の上下', async page => {
  await adds(page, 'k1', 'x', 'k2', 'y', 'k3');
  const all = async () => { await page.fill('#filter', ''); const r = await col(page, 'todo'); await page.fill('#filter', 'k'); return r; };
  await page.fill('#filter', 'k'); ok(await off(page, 'k1', 'up'), 'k1 up'); ok(await off(page, 'k3', 'down'), 'k3 down');
  await go(page, 'k3', 'up'); eq(await all(), ['k1', 'x', 'k3', 'y', 'k2'], '見えている隣と交換'); await go(page, 'k1', 'down'); eq(await all(), ['k3', 'x', 'k1', 'y', 'k2'], '下');
  await page.fill('#filter', 'x'); ok(await off(page, 'x', 'up') && await off(page, 'x', 'down'), '1枚だけ見えるときは disabled');
});
check('隠れたカードも上限に数える', async page => {
  await adds(page, 'h1', 'h2', 'v'); await go(page, 'h1', 'right'); await go(page, 'h2', 'right'); await page.fill('#filter', 'v'); await go(page, 'v', 'right');
  eq(await col(page, 'todo'), ['v'], 'todo'); ok(await text(page, '#error'), 'エラー');
});
check('移動と削除の取り消しは元の位置へ', async page => {
  await adds(page, 'a', 'b', 'c'); await go(page, 'b', 'right'); await page.click('#undo'); eq(await col(page, 'todo'), ['a', 'b', 'c'], '移動');
  await go(page, 'b', 'delete'); await page.click('#undo'); eq(await col(page, 'todo'), ['a', 'b', 'c'], '削除');
  await go(page, 'c', 'up'); await page.click('#undo'); eq(await col(page, 'todo'), ['a', 'b', 'c'], '入れ替え');
});
check('やり直しと、新しい操作で消えること', async page => {
  await adds(page, 'a', 'b'); await page.click('#undo'); eq(await col(page, 'todo'), ['a'], 'undo'); await page.click('#redo'); eq(await col(page, 'todo'), ['a', 'b'], 'redo');
  await page.click('#undo'); await add(page, ''); ok(!(await page.isDisabled('#redo')), '不正な入力で redo が消えた');
  await add(page, 'c'); ok(await page.isDisabled('#redo'), 'redo が残る');
});
check('取り消しは上限を無視して戻す', async page => {
  await adds(page, 'a', 'b'); await go(page, 'a', 'right'); await go(page, 'b', 'right'); await limits(page, '1', '3');
  await go(page, 'a', 'right'); await page.click('#undo'); eq(await col(page, 'doing'), ['a', 'b'], '戻る'); eq(await count(page, 'doing'), '2/1', '枚数');
});
check('上限の保存の取り消し', async page => {
  await limits(page, '', '7'); await page.click('#undo'); eq([await page.inputValue('#limit-doing'), await page.inputValue('#limit-review')], ['2', '3'], '欄'); eq(await count(page, 'doing'), '0/2', '枚数');
  await page.click('#redo'); eq([await page.inputValue('#limit-doing'), await count(page, 'review')], ['', '0/7'], 'redo');
});
check('開き直し', async page => {
  await adds(page, 'a', 'b', 'c'); await go(page, 'a', 'right'); await limits(page, '4', ''); await add(page, 'd'); await page.click('#undo'); await page.reload();
  eq(await col(page, 'todo'), ['b', 'c'], 'todo'); eq(await col(page, 'doing'), ['a'], 'doing'); eq(await count(page, 'doing'), '1/4', '上限');
  await page.click('#redo'); eq(await col(page, 'todo'), ['b', 'c', 'd'], 'redo'); await add(page, 'e'); await go(page, 'b', 'delete'); eq(await col(page, 'todo'), ['c', 'd', 'e'], 'id が重なった');
});
main();
