const path = require('path');
const { test, expect } = require('@playwright/test');
const AxeBuilder = require('@axe-core/playwright').default;

const help = 'file:///' + path.resolve(__dirname, '../../help.html').replace(/\\/g, '/');

test.use({ ...require('@playwright/test').devices['Desktop Chrome'] });

test('help.html has no serious/critical axe violations', async ({ page }) => {
  await page.goto(help);
  const results = await new AxeBuilder({ page }).analyze();
  const bad = results.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  expect(bad, JSON.stringify(bad.map((v) => v.id), null, 2)).toEqual([]);
});
