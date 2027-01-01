const { test, expect } = require('@playwright/test');
const { launchApp, waitWindow } = require('../helpers/electron');

test.describe.configure({ mode: 'serial' });

/** @type {{ app: import('playwright').ElectronApplication, bar: import('playwright').Page, note: import('playwright').Page }} */
let ctx;

test.beforeAll(async () => {
  ctx = await launchApp();
});

test.afterAll(async () => {
  if (ctx && ctx.app) await ctx.app.close();
});

test('smoke: bar and note windows load', async () => {
  await expect(ctx.bar.locator('#new')).toBeVisible();
  await expect(ctx.note.locator('#text')).toBeVisible();
  await expect(ctx.bar.locator('#count')).toContainText(/note/i);
});

test('journey: type, title, bold', async () => {
  await ctx.note.locator('#title').fill('PW Note');
  await ctx.note.locator('#text').click();
  await ctx.note.keyboard.type('hello sticky');
  await ctx.note.locator('#text').press('Control+A');
  await ctx.note.locator('#bold').click();
  const html = await ctx.note.locator('#text').innerHTML();
  expect(html.toLowerCase()).toMatch(/bold|font-weight/);
  await expect(ctx.note.locator('#title')).toHaveValue('PW Note');
});

test('journey: colour palette has 7 presets + custom + random', async () => {
  await ctx.note.locator('#colors').click();
  // 7 background presets + custom colour picker + random colours
  await expect(ctx.note.locator('#paletteRow .swatch')).toHaveCount(9);
  await expect(ctx.note.locator('#textColorRow .swatch')).toHaveCount(8);
  await ctx.note.locator('#paletteRow .swatch').nth(1).click();
});

test('journey: format pop B I U S', async () => {
  await ctx.note.locator('#format').click();
  await expect(ctx.note.locator('#formatPop')).toBeVisible();
  await expect(ctx.note.locator('#format')).toHaveClass(/on/);
  await expect(ctx.note.locator('#formatPop [data-cmd]')).toHaveCount(4);
});

test('journey: timer strip chips', async () => {
  await ctx.note.locator('#timer').click();
  await expect(ctx.note.locator('#tstrip')).toBeVisible();
  await expect(ctx.note.locator('#timer')).toHaveClass(/on/);
  await expect(ctx.note.locator('#tstrip [data-min]')).toHaveCount(3);
});

test('journey: AI pop has Custom prompt', async () => {
  await ctx.note.locator('#ai').click();
  await expect(ctx.note.locator('#ai-pop')).toBeVisible();
  await expect(ctx.note.locator('#ai')).toHaveClass(/on/);
  await expect(ctx.note.locator('#ai-custom')).toBeVisible();
  await ctx.note.locator('#ai-pop-close').click();
  await expect(ctx.note.locator('#ai-pop')).toBeHidden();
  await expect(ctx.note.locator('#ai')).not.toHaveClass(/on/);
});

test('journey: bar opens help', async () => {
  await ctx.bar.locator('#help').click();
  const help = await waitWindow(ctx.app, /help\.html/, 15000);
  await expect(help.locator('h1')).toBeVisible();
  await help.locator('#close').click().catch(() => {});
});

test('journey: bar opens AI settings tabs', async () => {
  await ctx.bar.locator('#ai').click();
  const ai = await waitWindow(ctx.app, /ai\.html/, 15000);
  await expect(ai.locator('#tab-settings')).toBeVisible();
  await ai.locator('#tab-settings').click();
  await expect(ai.locator('#s-provider')).toBeVisible();
  await ai.locator('#tab-dictation').click();
  await expect(ai.locator('#dict-listener-row')).toBeVisible();
  await ai.locator('#tab-speakers').click();
  await expect(ai.locator('#sp-pu-label')).toBeVisible();
});

test('journey: pin button toggles on class', async () => {
  const pin = ctx.note.locator('#pin');
  const before = await pin.getAttribute('class');
  await pin.click();
  const after = await pin.getAttribute('class');
  expect(after === before).toBeFalsy();
});
