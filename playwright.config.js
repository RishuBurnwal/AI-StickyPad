// @ts-check
const path = require('path');
const { defineConfig, devices } = require('@playwright/test');

const helpUrl = 'file:///' + path.resolve(__dirname, 'help.html').replace(/\\/g, '/');

module.exports = defineConfig({
  testDir: './tests',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 1,
  workers: 1,
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],
  timeout: 60000,
  expect: { timeout: 15000 },
  use: {
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  outputDir: 'test-results',
  projects: [
    { name: 'electron', testMatch: /e2e\/(electron|writes|ai-settings|history-colour)\.spec\.js/ },
    {
      name: 'chromium',
      testMatch: /e2e\/static\.spec\.js/,
      use: { ...devices['Desktop Chrome'] },
    },
    {
      name: 'firefox',
      testMatch: /e2e\/static\.spec\.js/,
      use: { ...devices['Desktop Firefox'] },
    },
    {
      name: 'webkit',
      testMatch: /e2e\/static\.spec\.js/,
      use: { ...devices['Desktop Safari'] },
    },
    { name: 'visual', testMatch: /visual\/.*\.spec\.js/ },
    {
      name: 'a11y',
      testMatch: /a11y\/.*\.spec\.js/,
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  metadata: { helpUrl },
});
