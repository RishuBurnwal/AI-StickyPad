const fs = require('fs');
const os = require('os');
const path = require('path');
const { _electron: electron } = require('@playwright/test');

const ROOT = path.resolve(__dirname, '../..');

async function launchApp() {
  const userData = fs.mkdtempSync(path.join(os.tmpdir(), 'sticky-pw-'));
  const app = await electron.launch({
    args: [
      ROOT,
      `--user-data-dir=${userData}`,
      '--remote-allow-origins=*',
    ],
    env: {
      ...process.env,
      ELECTRON_ENABLE_LOGGING: '1',
      // Keep notes, history copies and saved files out of the repo's Notes/.
      STICKY_NOTES_ROOT: path.join(userData, 'Notes'),
      STT_PYTHON: process.env.STT_PYTHON || 'C:\\Python314\\python.exe',
    },
    timeout: 45000,
  });
  const bar = await waitWindow(app, /bar\.html/, 30000);
  const note = await waitWindow(app, /note\.html/, 30000);
  return { app, bar, note, userData };
}

async function waitWindow(app, re, timeout) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    for (const w of app.windows()) {
      const u = w.url();
      if (re.test(u)) {
        await w.waitForLoadState('domcontentloaded');
        return w;
      }
    }
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error(`window matching ${re} not found. have: ${app.windows().map((w) => w.url()).join(', ')}`);
}

async function waitWindowOptional(app, re, timeout) {
  try {
    return await waitWindow(app, re, timeout);
  } catch {
    return null;
  }
}

module.exports = { launchApp, waitWindow, waitWindowOptional, ROOT };
