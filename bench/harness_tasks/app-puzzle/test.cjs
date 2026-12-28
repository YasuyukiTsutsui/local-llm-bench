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

const load = (page, b, score) => page.evaluate(([b, s]) => (s === null ? window.game.load(b) : window.game.load(b, s)), [b, score === undefined ? null : score]);
const board = page => page.$$eval('.cell', es => { const b = [[], [], [], []]; for (const e of es) b[+e.dataset.row][+e.dataset.col] = +e.dataset.value; return b; });
const num = async (page, id) => Number(await text(page, '#' + id));
const stats = async page => [await num(page, 'score'), await num(page, 'moves')];
const E = [0, 0, 0, 0];
// 期待の盤面と比べ、新しいタイル(2か4)がちょうど1つだけ空きに増えていること
async function after(page, want, m) {
  const got = await board(page);
  const diff = [];
  for (let r = 0; r < 4; r++) for (let c = 0; c < 4; c++) if (got[r][c] !== want[r][c]) diff.push([want[r][c], got[r][c]]);
  ok(diff.length === 1 && diff[0][0] === 0 && (diff[0][1] === 2 || diff[0][1] === 4), `${m}: 盤面 ${JSON.stringify(got)} / 寄せた直後は ${JSON.stringify(want)}`);
}
const STUCK = [[2, 4, 2, 4], [4, 2, 4, 2], [2, 4, 2, 4], [4, 2, 4, 2]];

check('新しいゲーム', async page => {
  const v = (await board(page)).flat(); eq(v.filter(x => x === 2 || x === 4).length, 2, 'タイル数'); eq(v.filter(x => x === 0).length, 14, '空き');
  eq(await stats(page), [0, 0], '点数と手数'); eq(await num(page, 'best'), 0, 'best'); eq(await text(page, '#status'), '', 'status'); ok(await page.isDisabled('#undo'), 'undo');
});
check('合体は先頭側から1回ずつ', async page => {
  await load(page, [[2, 2, 2, 0], [4, 4, 8, 0], [2, 2, 2, 2], E]); await page.click('#left');
  await after(page, [[4, 2, 0, 0], [8, 8, 0, 0], [4, 4, 0, 0], E], '左');
});
check('右・上・下', async page => {
  await load(page, [[2, 2, 2, 0], E, E, E]); await page.click('#right'); await after(page, [[0, 0, 2, 4], E, E, E], '右');
  await load(page, [[2, 0, 0, 0], [2, 0, 0, 0], [2, 0, 0, 0], E]); await page.click('#up'); await after(page, [[4, 0, 0, 0], [2, 0, 0, 0], E, E], '上');
  await load(page, [[2, 0, 0, 0], [2, 0, 0, 0], [2, 0, 0, 0], E]); await page.click('#down'); await after(page, [E, E, [2, 0, 0, 0], [4, 0, 0, 0]], '下');
});
check('矢印キー', async page => {
  await load(page, [[0, 0, 0, 8], E, E, E]); await page.keyboard.press('ArrowLeft'); await after(page, [[8, 0, 0, 0], E, E, E], '左キー');
  await load(page, [[8, 0, 0, 0], E, E, E]); await page.keyboard.press('ArrowDown'); await after(page, [E, E, E, [8, 0, 0, 0]], '下キー');
});
check('壁で区切る(横)', async page => {
  await load(page, [[2, -1, 0, 2], [0, 2, -1, 2], [-1, 0, 4, 4], E]); await page.click('#left');
  await after(page, [[2, -1, 2, 0], [2, 0, -1, 2], [-1, 8, 0, 0], E], '左');
});
check('壁で区切る(縦)', async page => {
  await load(page, [[2, 0, 0, 0], [2, 0, 0, 0], [-1, 0, 0, 0], [2, 0, 0, 0]]); await page.click('#down');
  await after(page, [[0, 0, 0, 0], [4, 0, 0, 0], [-1, 0, 0, 0], [2, 0, 0, 0]], '下');
});
check('変わらない操作は何もしない', async page => {
  const b = [[2, -1, 4, 0], [8, 0, 0, 0], E, E]; await load(page, b, 10); await page.click('#left');
  eq(await board(page), b, '盤面'); eq(await stats(page), [10, 0], '点数と手数'); ok(await page.isDisabled('#undo'), 'undo');
});
check('点数は合体2組以上で2倍', async page => {
  await load(page, [[2, 2, 0, 0], E, E, E], 100); await page.click('#left'); eq(await stats(page), [104, 1], '1組');
  await load(page, [[2, 2, 0, 0], [4, 4, 0, 0], E, E]); await page.click('#left'); eq(await stats(page), [24, 1], '2組');
  await load(page, [[2, 2, 2, 2], E, E, E]); await page.click('#left'); eq(await stats(page), [16, 1], '同じ行で2組');
});
check('やり直しは1手だけ', async page => {
  const b = [[2, 2, 0, 0], [0, 0, 0, 4], E, E]; await load(page, b, 8); await page.click('#left');
  const mid = await board(page); await page.click('#right'); await page.click('#undo');
  eq(await board(page), mid, '盤面'); eq(await stats(page), [12, 1], '点数と手数'); ok(await page.isDisabled('#undo'), '2回目が押せる');
});
check('何も変わらない操作はやり直しの状態を保つ', async page => {
  const W = [-1, -1, -1, -1]; const b = [[0, 4, -1, -1], W, W, W]; await load(page, b); await page.click('#left'); const mid = await board(page);
  await page.click('#up'); eq(await board(page), mid, '上は変化なし'); await page.click('#undo'); eq(await board(page), b, '戻り');
});
check('最高点はやり直しで下がらない', async page => {
  await load(page, [[8, 8, 0, 0], E, E, E], 50); eq(await num(page, 'best'), 50, 'load'); await page.click('#left'); eq(await num(page, 'best'), 66, '手のあと');
  await page.click('#undo'); eq([await num(page, 'score'), await num(page, 'best')], [50, 66], 'undo'); await load(page, [E, E, E, [2, 0, 0, 0]], 5); eq(await num(page, 'best'), 66, '小さい score');
});
check('ゲームオーバー', async page => {
  await load(page, STUCK); eq(await text(page, '#status'), 'ゲームオーバー', '詰み'); await page.click('#left'); eq(await board(page), STUCK, '動いた');
  await load(page, [[2, 4, 2, 4], [4, 2, 4, 2], [2, 4, 2, 4], [4, 2, 4, 4]]); eq(await text(page, '#status'), '', 'まだ合体できる');
});
check('壁を考えた詰みの判定', async page => {
  await load(page, [[2, -1, 2, 4], [4, 8, 16, 32], [2, 4, 8, 16], [32, 16, 4, 2]]); eq(await text(page, '#status'), 'ゲームオーバー', '壁をはさむと合体しない');
  await load(page, [[2, 4, -1, 0], [4, 8, 16, -1], [2, 4, 8, 16], [32, 16, 4, 2]]); eq(await text(page, '#status'), 'ゲームオーバー', '壁に囲まれた空きがあっても動けなければ詰み');
});
check('クリアと遊び続け', async page => {
  await load(page, [[1024, 1024, 0, 0], E, E, E]); eq(await text(page, '#status'), '', '前'); await page.click('#left'); eq(await text(page, '#status'), 'クリア', '後');
  await page.click('#down'); eq(await num(page, 'moves'), 2, '続けられる'); await load(page, [[2048, 4, 2, 4], [4, 2, 4, 2], [2, 4, 2, 4], [4, 2, 4, 2]]); eq(await text(page, '#status'), 'ゲームオーバー', '詰みが優先');
});
check('詰みになった手もやり直せる', async page => {
  const b = [[0, 8, 16, 32], [16, 32, 64, 128], [8, 16, 32, 64], [128, 64, 16, 8]];
  await load(page, b); await page.click('#left'); eq(await text(page, '#status'), 'ゲームオーバー', '詰み'); await page.click('#undo'); eq(await board(page), b, '戻り'); eq(await text(page, '#status'), '', 'status');
});
check('#new', async page => {
  await load(page, [[8, 8, -1, 0], E, E, E], 100); await page.click('#left'); await page.click('#new');
  const v = (await board(page)).flat(); eq(v.filter(x => x !== 0).length, 2, 'タイル数'); ok(v.every(x => [0, 2, 4].includes(x)), '壁が残る');
  eq(await stats(page), [0, 0], '点数と手数'); eq(await num(page, 'best'), 116, 'best'); ok(await page.isDisabled('#undo'), 'undo');
});
check('開き直し', async page => {
  const b = [[2, 2, -1, 0], [0, 0, 0, 4], E, E]; await load(page, b, 8); await page.click('#left'); const mid = await board(page); await page.reload();
  eq(await board(page), mid, '盤面'); eq(await stats(page), [12, 1], '点数と手数'); eq(await num(page, 'best'), 12, 'best');
  await page.click('#undo'); eq(await board(page), b, 'やり直し'); await page.reload(); eq(await board(page), b, '2回目'); ok(await page.isDisabled('#undo'), 'undo');
});
main();
