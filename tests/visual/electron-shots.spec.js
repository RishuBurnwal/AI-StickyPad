const fs = require('fs');
const path = require('path');
const { test } = require('@playwright/test');
const { launchApp } = require('../helpers/electron');

const outDir = path.resolve(__dirname, '../../test-results/screenshots');

test('screenshots: bar + note', async () => {
  fs.mkdirSync(outDir, { recursive: true });
  const { app, bar, note } = await launchApp();
  try {
    await bar.screenshot({ path: path.join(outDir, 'bar__desktop.png') });
    await note.screenshot({ path: path.join(outDir, 'note__desktop.png') });
  } finally {
    await app.close();
  }
});
