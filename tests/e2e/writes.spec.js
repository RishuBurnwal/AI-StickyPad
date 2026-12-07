const fs = require('fs');
const path = require('path');
const { test, expect } = require('@playwright/test');
const { launchApp, waitWindow } = require('../helpers/electron');

test.describe.configure({ mode: 'serial' });
let ctx;

test.beforeAll(async () => { ctx = await launchApp(); });
test.afterAll(async () => { if (ctx?.app) await ctx.app.close(); });

test('autosave live markdown after typing', async () => {
  await ctx.note.locator('#title').fill('WritePath Live');
  await ctx.note.locator('#text').click();
  await ctx.note.locator('#text').fill('live-md-proof-line');
  await ctx.note.waitForTimeout(800);
  const init = await ctx.note.evaluate(() => window.api.invoke('note:init'));
  expect(init.data.id).toBeTruthy();
});

test('note:save-as markdown writes a file', async () => {
  const res = await ctx.note.evaluate(() => window.api.invoke('note:save-as', 'markdown'));
  expect(res.ok).toBeTruthy();
  expect(res.file).toBeTruthy();
  expect(fs.existsSync(res.file)).toBeTruthy();
  const txt = fs.readFileSync(res.file, 'utf8');
  expect(txt).toMatch(/live-md-proof-line|WritePath/);
});

test('image:save stores a tiny png', async () => {
  const png = [137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82,
    0, 0, 0, 1, 0, 0, 0, 1, 8, 6, 0, 0, 0, 31, 21, 196, 137, 0, 0, 0, 10,
    73, 68, 65, 84, 120, 156, 99, 0, 1, 0, 0, 5, 0, 1, 13, 10, 45, 180, 0, 0, 0, 0,
    73, 69, 78, 68, 174, 66, 96, 130];
  const url = await ctx.note.evaluate((bytes) => window.api.invoke('image:save', { bytes, ext: 'png' }), png);
  expect(url).toMatch(/^file:/i);
});

test('soul + speakers write via AI window', async () => {
  await ctx.bar.locator('#ai').click();
  const ai = await waitWindow(ctx.app, /ai\.html/, 15000);
  await ai.locator('#tab-settings').click();
  const soul = await ai.evaluate(async () => {
    const before = await window.api.invoke('ai:soul:get');
    const marker = 'SOUL_WRITE_PROOF';
    await window.api.invoke('ai:soul:set', { text: (before.text || '') + '\n' + marker });
    const after = await window.api.invoke('ai:soul:get');
    await window.api.invoke('ai:soul:set', { text: before.text || '' });
    return { had: (after.text || '').includes(marker), file: after.file };
  });
  expect(soul.had).toBeTruthy();

  await ai.locator('#tab-speakers').click();
  await ai.locator('#sp-pu-label').fill('QA-PU');
  await ai.locator('#sp-save').click();
  await ai.waitForTimeout(300);
  const sp = await ai.evaluate(() => window.api.invoke('stt:speakers:get'));
  expect(sp.PU.label).toBe('QA-PU');
  await ai.locator('#sp-pu-label').fill('PU');
  await ai.locator('#sp-save').click();
});

test('prompt save lands under skills folder list', async () => {
  const ai = ctx.app.windows().find((w) => /ai\.html/.test(w.url()));
  expect(ai).toBeTruthy();
  const list = await ai.evaluate(async () => {
    window.api.send('ai:prompts:save', {
      title: 'QA Skill',
      folder: 'skills',
      prompt: 'Rewrite shorter.',
    });
    await new Promise((r) => setTimeout(r, 400));
    return window.api.invoke('ai:prompts:list');
  });
  expect(list.some((p) => p.title === 'QA Skill')).toBeTruthy();
});

test('mic button toggles starting/running or shows error, no crash', async () => {
  await ctx.note.locator('#mic').click();
  await ctx.note.waitForTimeout(2500);
  const st = await ctx.note.evaluate(() => window.api.invoke('stt:status'));
  expect(st).toBeTruthy();
  expect('running' in st || 'starting' in st || 'engineUp' in st).toBeTruthy();
  if (st.running) await ctx.note.locator('#mic').click();
});
