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

async function add(page, name, qty = 1, category = '文具', threshold = 0) {
  await page.fill('#name', name); await page.selectOption('#category', category); await page.fill('#qty', String(qty)); await page.fill('#threshold', String(threshold)); await page.click('#add');
}
const SEED = [
  { id: 3, name: 'ペン', category: '文具', qty: 5, threshold: 2 },
  { id: 7, name: '電池', category: '消耗品', qty: 0, threshold: 4 },
  { id: 8, name: 'マウス', category: '機器', qty: 2, threshold: 2 },
];
async function seed(page, data = SEED) { await page.evaluate(d => localStorage.setItem('inventory-v1', JSON.stringify(d)), data); await page.reload(); }
const names = page => texts(page, '#rows tr td.name');
const row = (page, n) => page.locator('#rows tr').filter({ has: page.locator('td.name', { hasText: new RegExp('^' + n + '$') }) });
const qty = (page, n) => row(page, n).locator('td.qty').first().textContent();
const act = (page, n, c) => row(page, n).locator('.' + c).click();
const pick = (page, n) => row(page, n).locator('input.pick').check();
const stored = page => page.evaluate(() => JSON.parse(localStorage.getItem('inventory-v1')));
const hist = page => page.$$eval('#history li', es => es.map(e => ['.h-type', '.h-name', '.h-delta'].map(s => e.querySelector(s).textContent.trim()).join(' ')));
const picked = page => text(page, '#picked-count');
const bulkIn = async (page, v) => { await page.fill('#bulk-qty', v); await page.click('#bulk-in'); };
const totals = async page => [await text(page, '#total-items'), await text(page, '#total-qty'), await text(page, '#total-low')];
const csv = async page => { await page.click('#history-csv'); return (await page.inputValue('#csv')).replace(/\n$/, '').split('\n'); };

check('既存のデータを読める', async page => {
  await seed(page); eq(await names(page), ['ペン', '電池', 'マウス'], '一覧'); eq(await totals(page), ['3', '7', '2'], '集計'); eq(await picked(page), '0件選択', '新機能'); eq(await hist(page), [], '履歴');
});
check('既存の追加と保存の形', async page => {
  await seed(page); await add(page, ' のり ', 3, '消耗品', 1); eq(await stored(page), [...SEED, { id: 9, name: 'のり', category: '消耗品', qty: 3, threshold: 1 }], '保存'); eq(await hist(page), ['登録 のり +3'], '履歴');
});
check('失敗した追加は記録しない', async page => {
  await add(page, 'a', 1); await add(page, 'a', 2); ok(await text(page, '#error'), '重複'); await add(page, 'b', -1); await add(page, '', 1);
  eq(await names(page), ['a'], '一覧'); eq(await hist(page), ['登録 a +1'], '履歴');
});
check('+1 と -1 の記録', async page => {
  await seed(page); await act(page, 'ペン', 'plus'); await act(page, 'ペン', 'minus'); await act(page, '電池', 'minus');
  eq(await qty(page, '電池'), '0', '0 より下'); eq(await hist(page), ['出庫 ペン -1', '入庫 ペン +1'], '履歴'); eq(await text(page, '#history li .h-date'), '2026-05-15', '日付');
});
check('削除の記録と数量0', async page => {
  await seed(page); await act(page, 'ペン', 'delete'); await act(page, '電池', 'delete'); await add(page, 'z', 0);
  eq(await hist(page), ['登録 z +0', '削除 電池 -0', '削除 ペン -5'], '履歴'); eq(await names(page), ['マウス', 'z'], '一覧');
});
check('既存の検索・絞り込み・並べ替え', async page => {
  await seed(page); await page.fill('#search', 'ペ'); eq(await names(page), ['ペン'], '検索'); await page.fill('#search', '');
  await page.selectOption('#sort', 'qty'); eq(await names(page), ['電池', 'マウス', 'ペン'], '数量順'); await page.check('#low-only'); eq(await names(page), ['電池', 'マウス'], '不足');
  await page.selectOption('#filter', '機器'); eq(await names(page), ['マウス'], '分類'); eq(await totals(page), ['3', '7', '2'], '集計は全体'); eq(await picked(page), '0件選択', '新機能');
});
check('選択は絞り込みでも残る', async page => {
  await seed(page); await pick(page, 'ペン'); await pick(page, '電池'); eq(await picked(page), '2件選択', '数');
  await page.selectOption('#filter', '機器'); eq(await picked(page), '2件選択', '絞り込み中'); await page.selectOption('#filter', ''); await page.selectOption('#sort', 'qty'); await act(page, 'ペン', 'plus');
  ok(await row(page, 'ペン').locator('input.pick').isChecked() && await row(page, '電池').locator('input.pick').isChecked(), 'チェックが消えた');
});
check('全選択は表示中だけ', async page => {
  await seed(page); await pick(page, 'ペン'); await page.selectOption('#filter', '機器'); ok(!(await page.isChecked('#pick-all')), '未選択の行がある');
  await page.check('#pick-all'); eq(await picked(page), '2件選択', '選択'); await page.uncheck('#pick-all'); eq(await picked(page), '1件選択', '解除は表示中だけ');
  await page.selectOption('#filter', ''); await page.check('#pick-all'); eq(await picked(page), '3件選択', '全部'); await page.fill('#search', 'zzz'); ok(!(await page.isChecked('#pick-all')), '0件でチェック');
});
check('pick-all の状態が追従する', async page => {
  await seed(page); await pick(page, 'ペン'); await page.selectOption('#filter', '文具'); ok(await page.isChecked('#pick-all'), '全部選択なのに外れている');
  await page.selectOption('#filter', ''); ok(!(await page.isChecked('#pick-all')), '一部なのにチェック');
});
check('まとめて入庫は隠れた行にも効く', async page => {
  await seed(page); await pick(page, 'ペン'); await pick(page, '電池'); await page.selectOption('#filter', '文具'); await bulkIn(page, '10'); await page.selectOption('#filter', '');
  eq([await qty(page, 'ペン'), await qty(page, '電池'), await qty(page, 'マウス')], ['15', '10', '2'], '数量'); eq(await picked(page), '0件選択', '解除');
  eq((await hist(page)).sort(), ['入庫 ペン +10', '入庫 電池 +10'], '履歴'); eq(await totals(page), ['3', '27', '1'], '集計');
});
check('不正なまとめて操作', async page => {
  await seed(page); await page.click('#bulk-delete'); ok(await text(page, '#error'), '未選択'); await pick(page, 'ペン');
  for (const v of ['', '0', '-1', '1.5', 'a']) { await bulkIn(page, v); ok(await text(page, '#error'), 'エラー ' + v); eq(await qty(page, 'ペン'), '5', '数量 ' + v); }
  eq(await picked(page), '1件選択', '選択は残る'); eq(await hist(page), [], '履歴'); await bulkIn(page, '1'); eq(await text(page, '#error'), '', 'エラーが残る');
});
check('まとめて分類変更', async page => {
  await seed(page); await pick(page, 'ペン'); await pick(page, 'マウス'); await page.selectOption('#bulk-category', '消耗品'); await page.click('#bulk-move');
  eq((await stored(page)).map(i => i.category), ['消耗品', '消耗品', '消耗品'], '保存'); eq(Object.keys((await stored(page))[0]).sort(), ['category', 'id', 'name', 'qty', 'threshold'], '形'); eq(await hist(page), [], '履歴'); eq(await picked(page), '0件選択', '解除');
});
check('まとめて削除', async page => {
  await seed(page); await pick(page, 'ペン'); await pick(page, 'マウス'); await page.click('#bulk-delete');
  eq(await names(page), ['電池'], '一覧'); eq((await hist(page)).sort(), ['削除 ペン -5', '削除 マウス -2'], '履歴'); eq(await picked(page), '0件選択', '解除');
});
check('削除した品目は選択に残らない', async page => {
  await seed(page); await pick(page, 'マウス'); await act(page, 'マウス', 'delete'); eq(await picked(page), '0件選択', '数'); await add(page, 'new', 1); ok(!(await row(page, 'new').locator('input.pick').isChecked()), '同じ id が選択された');
});
check('読み込みで履歴と選択を空に', async page => {
  await seed(page); await act(page, 'ペン', 'plus'); await pick(page, 'ペン'); await page.fill('#json', '[{"id":1}]'); await page.click('#import');
  ok(await text(page, '#error'), '形式'); eq((await hist(page)).length, 1, '失敗で消えた'); eq(await picked(page), '1件選択', '失敗で選択が消えた');
  await page.click('#export'); eq(Object.keys(JSON.parse(await page.inputValue('#json'))[0]).sort(), ['category', 'id', 'name', 'qty', 'threshold'], '書き出しの形'); await page.click('#import');
  eq(await hist(page), [], '履歴'); eq(await picked(page), '0件選択', '選択'); eq(await names(page), ['ペン', '電池', 'マウス'], '一覧');
});
check('CSV', async page => {
  await add(page, 'A4,白', 2); await add(page, 'テープ"幅広"', 0); await act(page, 'A4,白', 'plus');
  eq(await csv(page), ['date,type,name,delta', '2026-05-15,登録,"A4,白",+2', '2026-05-15,登録,"テープ""幅広""",+0', '2026-05-15,入庫,"A4,白",+1'], 'CSV');
});
check('履歴は100件まで', async page => {
  await add(page, 'a', 0); for (let i = 0; i < 101; i++) await page.evaluate(() => document.querySelector('#rows .plus').click());
  eq((await hist(page)).length, 100, '件数'); eq((await csv(page)).length, 101, 'CSV'); ok(!(await hist(page)).some(h => h.startsWith('登録')), '古いものが残る');
});
check('開き直しても履歴が残る', async page => {
  await add(page, '<i>x</i>', 4); await page.reload(); eq(await hist(page), ['登録 <i>x</i> +4'], '履歴'); eq(await page.locator('#history i').count(), 0, 'HTML になった');
  await act(page, '<i>x</i>', 'plus'); eq(await hist(page), ['入庫 <i>x</i> +1', '登録 <i>x</i> +4'], '追記');
});
main();
