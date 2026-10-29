const path = require('path');
const { test, expect } = require('@playwright/test');

const help = 'file:///' + path.resolve(__dirname, '../../help.html').replace(/\\/g, '/');

test('help.html loads without HTTP (file) and shows cheat sheet', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  await page.goto(help);
  await expect(page.locator('h1')).toContainText(/StickyPad|Help/i);
  expect(errors).toEqual([]);
});

test('help.html has hotkey table content', async ({ page }) => {
  await page.goto(help);
  const body = await page.locator('body').innerText();
  expect(body).toMatch(/Ctrl/i);
});
