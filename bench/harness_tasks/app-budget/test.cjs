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

async function add(page, date, cat, amount, memo = '') {
  await page.fill('#date', date); await page.selectOption('#category', cat);
  await page.fill('#amount', String(amount)); await page.fill('#memo', memo); await page.click('#add');
}
async function month(page, m) { await page.fill('#month', m); await page.locator('#month').dispatchEvent('change'); }
async function budget(page, values) {
  for (const [k, v] of Object.entries(values)) await page.fill('#budget-' + k, String(v));
  await page.click('#save-budget');
}
const amounts = page => texts(page, '#entries li .amount');
const memos = page => texts(page, '#entries li .memo');
const sum = async (page, k) => [await text(page, `#sum-${k} .limit`), await text(page, `#sum-${k} .spent`), await text(page, `#sum-${k} .remain`)];
const over = (page, k) => page.getAttribute('#sum-' + k, 'data-over');
const row = (page, memo) => page.locator('#entries li').filter({ hasText: memo });

check('最初の状態', async page => {
  eq(await page.inputValue('#month'), '2026-05', '月'); eq(await page.inputValue('#date'), '2026-05-15', '日付');
  eq(await text(page, '#total'), '0円', '合計'); eq(await sum(page, 'food'), ['なし', '0円', 'なし'], '集計');
  ok(await page.isDisabled('#undo'), 'undo が disabled でない'); ok(!(await page.isVisible('#cancel-edit')), '編集していないのに cancel-edit が見える');
});
check('追加と並び順', async page => {
  await add(page, '2026-05-10', 'food', 1200, 'a'); await add(page, '2026-05-02', 'fun', 300, 'b'); await add(page, '2026-05-10', 'daily', 50, 'c');
  eq(await memos(page), ['b', 'a', 'c'], '順'); eq(await amounts(page), ['300円', '1,200円', '50円'], '金額'); eq(await text(page, '#total'), '1,550円', '合計');
  eq(await texts(page, '#entries li .cat'), ['娯楽', '食費', '日用品'], '分類'); eq(await page.inputValue('#amount'), '', '金額欄'); eq(await page.inputValue('#date'), '2026-05-10', '日付は残す');
});
check('不正な金額と日付', async page => {
  for (const v of ['', '0', '-5', '1.5', '1,000', '12a', '10000001']) {
    await add(page, '2026-05-10', 'food', v);
    eq(await page.locator('#entries li').count(), 0, `金額 ${v}`); ok(await text(page, '#error'), `エラーが出ない ${v}`);
  }
  await add(page, '', 'food', 100); eq(await page.locator('#entries li').count(), 0, '日付なし'); ok(await page.isDisabled('#undo'), '失敗が履歴に入った');
  await add(page, '2026-05-10', 'food', 10000000); eq(await amounts(page), ['10,000,000円'], '上限値'); eq(await text(page, '#error'), '', 'エラーが残る');
});
check('別の月の支出', async page => {
  await add(page, '2026-04-30', 'food', 500, 'apr'); eq(await page.inputValue('#month'), '2026-05', '月が変わった'); eq(await memos(page), [], '5月');
  await month(page, '2026-04'); eq(await memos(page), ['apr'], '4月'); eq(await text(page, '#total'), '500円', '合計');
});
check('メモは文字として表示', async page => {
  await add(page, '2026-05-10', 'food', 1, '<b>x</b>&amp;');
  eq(await memos(page), ['<b>x</b>&amp;'], 'メモ'); eq(await page.locator('#entries b').count(), 0, 'HTML になった');
});
check('編集は上書きで順が変わらない', async page => {
  await add(page, '2026-05-10', 'food', 100, 'a'); await add(page, '2026-05-10', 'food', 200, 'b');
  await row(page, 'a').locator('.edit').click();
  eq([await page.inputValue('#date'), await page.inputValue('#category'), await page.inputValue('#amount'), await page.inputValue('#memo')], ['2026-05-10', 'food', '100', 'a'], 'フォーム');
  ok(await page.isVisible('#cancel-edit'), 'cancel-edit が見えない');
  await page.fill('#amount', '150'); await page.click('#add');
  eq(await memos(page), ['a', 'b'], '順'); eq(await amounts(page), ['150円', '200円'], '金額'); ok(!(await page.isVisible('#cancel-edit')), '編集が終わらない');
});
check('不正な上書きと編集の中止', async page => {
  await add(page, '2026-05-10', 'food', 100, 'a');
  await row(page, 'a').locator('.edit').click(); await page.fill('#amount', '0'); await page.click('#add');
  eq(await amounts(page), ['100円'], '不正な上書き'); ok(await page.isVisible('#cancel-edit'), '編集が終わった');
  await page.fill('#amount', '999'); await page.click('#cancel-edit');
  eq(await amounts(page), ['100円'], '中止'); eq(await page.inputValue('#amount'), '', '金額欄');
  await add(page, '2026-05-10', 'food', 5, 'b'); eq(await amounts(page), ['100円', '5円'], '中止後は追加');
});
check('編集中の削除', async page => {
  await add(page, '2026-05-10', 'food', 100, 'a'); await row(page, 'a').locator('.edit').click(); await row(page, 'a').locator('.delete').click();
  eq(await page.inputValue('#amount'), '', '金額欄'); ok(!(await page.isVisible('#cancel-edit')), '編集が残る');
  await add(page, '2026-05-10', 'food', 7, 'b'); eq(await amounts(page), ['7円'], '追加できる');
});
check('予算と残りと超過', async page => {
  await budget(page, { food: 1000, daily: 0 }); await add(page, '2026-05-10', 'food', 1000);
  eq(await sum(page, 'food'), ['1,000円', '1,000円', '0円'], 'ちょうど'); eq(await over(page, 'food'), 'false', 'ちょうどは超過でない');
  await add(page, '2026-05-10', 'food', 1200); eq(await sum(page, 'food'), ['1,000円', '2,200円', '-1,200円'], '超過'); eq(await over(page, 'food'), 'true', 'data-over');
  eq(await sum(page, 'daily'), ['0円', '0円', '0円'], '0円の上限'); eq(await over(page, 'fun'), 'false', '上限なし');
});
check('予算は後の月に引き継ぐ', async page => {
  await budget(page, { food: 1000 }); await month(page, '2026-08'); eq(await page.inputValue('#budget-food'), '1000', '欄'); eq(await text(page, '#sum-food .limit'), '1,000円', '8月');
  await budget(page, { food: '' }); await month(page, '2026-09'); eq(await text(page, '#sum-food .limit'), 'なし', '9月');
  await month(page, '2026-07'); eq(await text(page, '#sum-food .limit'), '1,000円', '7月'); await month(page, '2026-04'); eq(await text(page, '#sum-food .limit'), 'なし', '4月');
});
check('不正な予算は何も保存しない', async page => {
  await budget(page, { food: 100 }); await budget(page, { food: 200, fun: '-1' });
  ok(await text(page, '#error'), 'エラーが出ない'); eq(await text(page, '#sum-food .limit'), '100円', '一部が保存された');
});
check('繰り越しは何か月も積み上がる', async page => {
  await month(page, '2026-03'); await budget(page, { food: 1000 });
  await add(page, '2026-03-05', 'food', 400); await add(page, '2026-04-05', 'food', 300);
  await month(page, '2026-05'); eq(await text(page, '#sum-food .limit'), '1,000円', 'オフ');
  await page.check('#carry'); eq(await sum(page, 'food'), ['2,300円', '0円', '2,300円'], 'オン');
  await page.uncheck('#carry'); eq(await text(page, '#sum-food .limit'), '1,000円', 'オフに戻す');
});
check('使いすぎと上限なしは繰り越さない', async page => {
  await page.check('#carry'); await month(page, '2025-12'); await budget(page, { food: 1000, fun: 500 });
  await add(page, '2025-12-05', 'food', 1500); await month(page, '2026-01'); eq(await text(page, '#sum-food .limit'), '1,000円', '超過の翌月(年またぎ)'); eq(await text(page, '#sum-fun .limit'), '1,000円', '年またぎの繰越');
  await month(page, '2026-02'); await budget(page, { food: 1000, fun: '' }); await month(page, '2026-03'); await budget(page, { food: 1000, fun: 500 });
  eq(await text(page, '#sum-fun .limit'), '500円', '上限なしの翌月');
});
check('取り消しは追加・上書き・削除を順に戻す', async page => {
  await add(page, '2026-05-10', 'food', 100, 'a'); await add(page, '2026-05-10', 'food', 200, 'b');
  await row(page, 'a').locator('.edit').click(); await page.fill('#amount', '150'); await page.click('#add');
  await row(page, 'b').locator('.delete').click();
  await page.click('#undo'); eq(await amounts(page), ['150円', '200円'], '削除を戻す');
  await page.click('#undo'); eq(await amounts(page), ['100円', '200円'], '上書きを戻す');
  await page.click('#undo'); await page.click('#undo'); eq(await amounts(page), [], '追加を戻す'); ok(await page.isDisabled('#undo'), 'disabled');
});
check('予算の取り消し', async page => {
  await budget(page, { food: 100 }); await budget(page, { food: 200 }); await page.check('#carry');
  await page.click('#undo'); eq(await text(page, '#sum-food .limit'), '100円', '1回目'); eq(await page.inputValue('#budget-food'), '100', '欄');
  await page.click('#undo'); eq(await text(page, '#sum-food .limit'), 'なし', '2回目'); ok(await page.isChecked('#carry'), 'carry が戻った');
});
check('取り消しは20件まで', async page => {
  for (let i = 1; i <= 22; i++) await add(page, '2026-05-10', 'food', i);
  for (let i = 0; i < 20; i++) await page.click('#undo');
  eq(await amounts(page), ['1円', '2円'], '残り'); ok(await page.isDisabled('#undo'), 'disabled');
});
check('編集中の取り消し', async page => {
  await add(page, '2026-05-10', 'food', 100, 'a'); await add(page, '2026-05-10', 'food', 200, 'b');
  await row(page, 'b').locator('.edit').click(); await page.click('#undo');
  eq(await page.inputValue('#amount'), '', '金額欄'); ok(!(await page.isVisible('#cancel-edit')), '編集が残る'); eq(await amounts(page), ['100円'], '一覧');
});
check('開き直し', async page => {
  await budget(page, { food: 1000 }); await add(page, '2026-05-10', 'food', 100, 'a'); await page.check('#carry'); await page.reload();
  eq(await memos(page), ['a'], '一覧'); eq(await text(page, '#sum-food .remain'), '900円', '残り'); ok(await page.isChecked('#carry'), 'carry');
  await page.click('#undo'); eq(await memos(page), [], '開き直し後の取り消し');
  await add(page, '2026-05-10', 'food', 1, 'x'); await add(page, '2026-05-10', 'food', 2, 'y'); await page.reload(); await add(page, '2026-05-10', 'food', 3, 'z');
  await row(page, 'y').locator('.delete').click(); eq(await memos(page), ['x', 'z'], 'id が重なった');
});
check('壊れた保存データ', async page => {
  await add(page, '2026-05-10', 'food', 100);
  await page.evaluate(() => { for (const k of Object.keys(localStorage)) localStorage.setItem(k, '{broken'); });
  await page.reload(); eq(await page.locator('#entries li').count(), 0, '一覧'); await add(page, '2026-05-10', 'food', 5); eq(await amounts(page), ['5円'], '追加');
});
main();
