const { test, expect } = require('@playwright/test');
const { launchApp, waitWindow } = require('../helpers/electron');

test.describe.configure({ mode: 'serial' });
let ctx;

const noteWindows = (app) => app.windows().filter((w) => /note\.html/.test(w.url()));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function openHistory() {
  const existing = ctx.app.windows().find((w) => /history\.html/.test(w.url()));
  if (existing) return existing;
  await ctx.bar.locator('#history').click();
  return waitWindow(ctx.app, /history\.html/, 15000);
}

async function historyList(hist) {
  return hist.evaluate(() => window.api.invoke('history:list'));
}

async function cutNote(win) {
  await win.evaluate(() => window.api.send('note:delete'));
  await sleep(500);
}

test.beforeAll(async () => { ctx = await launchApp(); });
test.afterAll(async () => { if (ctx?.app) await ctx.app.close(); });

test('colour palette: custom background, text colour, random', async () => {
  const note = ctx.note;
  await note.evaluate(() => document.getElementById('colors').click());

  // 7 preset circles + custom picker + random
  expect(await note.locator('#paletteRow .swatch').count()).toBe(9);
  expect(await note.locator('#textColorRow .swatch').count()).toBeGreaterThanOrEqual(7);

  await note.evaluate(() => {
    const inp = document.querySelector('#paletteRow .swatch.custom input');
    inp.value = '#123456';
    inp.dispatchEvent(new Event('input', { bubbles: true }));
  });
  let init = await note.evaluate(() => window.api.invoke('note:init'));
  expect(init.data.color).toBe('#123456');

  await note.evaluate(() => {
    document.querySelectorAll('#textColorRow .swatch')[2].click();
  });
  init = await note.evaluate(() => window.api.invoke('note:init'));
  expect(init.data.textColor).toBe('#1c60c8');
  const ink = await note.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--ink').trim());
  expect(ink).toBe('#1c60c8');

  await note.locator('#paletteRow .swatch.random').click();
  init = await note.evaluate(() => window.api.invoke('note:init'));
  expect(init.data.color).toMatch(/^#[0-9a-f]{6}$/i);
  expect(init.data.textColor).toMatch(/^#[0-9a-f]{6}$/i);
});

test('default note is pinned at the top of history', async () => {
  const hist = await openHistory();
  const list = await historyList(hist);
  const home = list.find((e) => e.id === 'home');
  expect(home).toBeTruthy();
  expect(home.histPinned).not.toBe(false);
  expect(list[0].id).toBe('home');
});

test('cut note lands in history; pin keeps it on top; click opens it', async () => {
  const before = noteWindows(ctx.app).length;
  await ctx.note.evaluate(() => window.api.send('note:new'));
  await sleep(600);
  const wins = noteWindows(ctx.app);
  expect(wins.length).toBeGreaterThan(before);
  const extra = wins[wins.length - 1];
  const marker = 'HIST_MARKER_' + Date.now();
  await extra.locator('#text').click();
  await extra.locator('#text').fill(marker);
  await sleep(500);
  await cutNote(extra);

  // wait for history window update
  const hist = await openHistory();
  await sleep(400);
  let list = await historyList(hist);
  const entry = list.find((e) => String(e.text || '').includes(marker));
  expect(entry, 'cut note must appear in history').toBeTruthy();
  expect(entry.histPinned === true).toBeFalsy();

  // pin it -> moves to top of pinned group (below default/home)
  await hist.evaluate((key) => window.api.send('history:pin', { key, pin: true }), entry.key);
  await sleep(400);
  list = await historyList(hist);
  const pinned = list.find((e) => e.key === entry.key);
  expect(pinned.histPinned).toBe(true);
  const idxPinned = list.findIndex((e) => e.key === entry.key);
  const idxHome = list.findIndex((e) => e.id === 'home');
  expect(idxPinned).toBe(idxHome + 1);

  // clicking a history item opens the note and closes the history window
  await hist.locator('.item', { hasText: marker }).click();
  await sleep(800);
  expect(noteWindows(ctx.app).some((w) => /note\.html/.test(w.url()))).toBeTruthy();
  expect(ctx.app.windows().some((w) => /history\.html/.test(w.url()))).toBe(false);
});

test('clear all keeps pinned notes and the default note', async () => {
  // auto-confirm the native dialog in the main process
  await ctx.app.evaluate(({ dialog }) => {
    dialog.showMessageBox = async () => ({ response: 0 });
  });

  // create + cut two fresh notes, pin one of them
  for (let i = 0; i < 2; i += 1) {
    await ctx.note.evaluate(() => window.api.send('note:new'));
    await sleep(500);
    const wins = noteWindows(ctx.app);
    const w = wins[wins.length - 1];
    await w.locator('#text').click();
    await w.locator('#text').fill('CLEAR_MARK_' + i + '_' + Date.now());
    await sleep(400);
    await cutNote(w);
  }

  const hist = await openHistory();
  await sleep(400);
  let list = await historyList(hist);
  const clearEntries = list.filter((e) => String(e.text || '').includes('CLEAR_MARK_') && e.id !== 'home');
  expect(clearEntries.length).toBeGreaterThanOrEqual(2);
  await hist.evaluate((key) => window.api.send('history:pin', { key, pin: true }), clearEntries[0].key);
  await sleep(300);

  await hist.evaluate(() => window.api.send('history:clear'));
  await sleep(600);
  list = await historyList(hist);
  expect(list.some((e) => e.id === 'home')).toBeTruthy();
  expect(list.some((e) => e.key === clearEntries[0].key)).toBeTruthy();
  const remaining = list.filter((e) => String(e.text || '').includes('CLEAR_MARK_'));
  expect(remaining.length).toBe(1);
});

test('default note can be cut, stays in history, and restores', async () => {
  const hist = await openHistory();
  await cutNote(ctx.note);
  await sleep(500);
  let list = await historyList(hist);
  const home = list.find((e) => e.id === 'home');
  expect(home, 'default note stays in history after cut').toBeTruthy();
  expect(home.live).toBeFalsy();
  expect(home.histPinned).not.toBe(false);

  await hist.evaluate(() => window.api.send('history:restore', 'home'));
  await sleep(800);
  expect(noteWindows(ctx.app).length).toBeGreaterThanOrEqual(1);
  list = await historyList(hist);
  const homeAfter = list.find((e) => e.id === 'home');
  expect(homeAfter.live).toBeTruthy();
});
