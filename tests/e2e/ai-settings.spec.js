const fs = require('fs');
const path = require('path');
const { test, expect } = require('@playwright/test');
const { launchApp, waitWindow } = require('../helpers/electron');

test.describe.configure({ mode: 'serial' });
let ctx;
let ai;

const EVID = path.join(__dirname, '..', '..', 'memory', 'evidence');

test.beforeAll(async () => {
  fs.mkdirSync(EVID, { recursive: true });
  ctx = await launchApp();
  await ctx.bar.locator('#ai').click();
  ai = await waitWindow(ctx.app, /ai\.html/, 15000);
  await ai.waitForLoadState('domcontentloaded');
  // Click through the DOM: the window can be shown a moment after load, which
  // makes Playwright's stability check flaky.
  await ai.evaluate(() => document.getElementById('tab-settings').click());
  await ai.waitForFunction(() => document.getElementById('page-settings').classList.contains('show'));
});

test.afterAll(async () => {
  // restore a sane provider so the user's next launch is not stuck on a keyless one
  if (ai) {
    await ai.evaluate(() => window.api.send('ai:settings:set', {
      provider: 'gemini', autoFallback: true, offlineFallback: true,
    }));
  }
  if (ctx?.app) await ctx.app.close();
});

test('fallback toggles render, save and persist', async () => {
  const auto = ai.locator('#s-auto-fallback');
  const off = ai.locator('#s-offline-fallback');
  await expect(auto).toBeVisible();
  await expect(off).toBeVisible();

  await auto.uncheck();
  await off.uncheck();
  await ai.waitForTimeout(250);
  await ai.screenshot({ path: path.join(EVID, 'settings-fallback-off.png') });

  let s = (await ai.evaluate(() => window.api.invoke('ai:settings:get'))).settings;
  expect(s.autoFallback).toBe(false);
  expect(s.offlineFallback).toBe(false);

  await auto.check();
  await off.check();
  await ai.waitForTimeout(250);
  s = (await ai.evaluate(() => window.api.invoke('ai:settings:get'))).settings;
  expect(s.autoFallback).toBe(true);
  expect(s.offlineFallback).toBe(true);
  await ai.screenshot({ path: path.join(EVID, 'settings-fallback-on.png') });
});

test('system prompt is editable and persisted', async () => {
  const marker = 'ALWAYS ANSWER IN HINGLISH. Keep replies short.';
  await ai.locator('#sys-text').fill(marker);
  await ai.locator('#sys-save').click();
  await ai.waitForTimeout(250);
  const s = (await ai.evaluate(() => window.api.invoke('ai:settings:get'))).settings;
  expect(s.systemPrompt).toBe(marker);
  await ai.locator('#status-sys').waitFor({ state: 'visible' });
  expect(await ai.locator('#status-sys').textContent()).toContain('Saved');
  await ai.screenshot({ path: path.join(EVID, 'settings-system-prompt.png') });
});

test('offlineFallback ON writes a local draft when the provider has no key', async () => {
  const info = await ai.evaluate(() => window.api.invoke('ai:settings:get'));
  const keyless = info.providers.find((p) => p.keyCount === 0);
  expect(keyless, 'need at least one keyless provider for this test').toBeTruthy();

  await ai.evaluate((id) => window.api.send('ai:settings:set', {
    provider: id, model: '', autoFallback: false, offlineFallback: true,
  }), keyless.id);

  const res = await ctx.note.evaluate(() => window.api.invoke('ai:run', {
    prompt: 'write a short offline note',
  }));
  expect(res.ok).toBeTruthy();
  expect(res.usedProvider).toBe('offline');
  const init = await ctx.note.evaluate(() => window.api.invoke('note:init'));
  const body = JSON.stringify(init.data);
  expect(body).toMatch(/Offline|offline fallback/i);
  await ctx.note.screenshot({ path: path.join(EVID, 'offline-fallback-note.png') });
});

test('offlineFallback OFF surfaces the real error instead of a draft', async () => {
  const info = await ai.evaluate(() => window.api.invoke('ai:settings:get'));
  const keyless = info.providers.find((p) => p.keyCount === 0);
  await ai.evaluate((id) => window.api.send('ai:settings:set', {
    provider: id, model: '', autoFallback: false, offlineFallback: false,
  }), keyless.id);

  let err = null;
  try {
    const res = await ctx.note.evaluate(() => window.api.invoke('ai:run', {
      prompt: 'write a short note',
    }));
    if (res && res.ok === false) err = res.message || 'error';
  } catch (e) { err = String(e.message || e); }
  expect(err).toBeTruthy();
  expect(err).toMatch(/key|API|provider/i);
});
