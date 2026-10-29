# AGENT_NOTES — Playwright QA loop

## Phase 0 — Project Report (2026-10-29)

| Field | Reality |
|-------|---------|
| Type | **Electron desktop app**, not a web server |
| Framework | Electron 33, vanilla HTML/JS (`main.js`, `note.html`, `bar.html`, `ai.html`, `help.html`, `history.html`) |
| Package manager | npm |
| Scripts | `npm start` → `electron .`; `npm dist` → electron-builder portable |
| Port / routes | **None.** `file://` windows, IPC via `preload.js` |
| Existing tests | **None** (no jest/playwright/eslint/tsc) |
| Linter / tsc | **Not configured** |
| Env | `.env` API keys (never commit) |

**Playwright guide mismatch (blocking if followed literally):**
- `webServer` + `baseURL` HTTP 200: there is no HTTP server.
- chromium+webkit+firefox 100% on “routes”: Chromium inside Electron is the product; Safari/Firefox cannot host `window.api` IPC.
- Responsive 375/768/1440: frameless always-on-top windows, not a responsive website.
- `npm run build`: no webpack/vite build; production = `electron-builder`.

**Adaptation (justified):**
1. Primary project: **Electron** via Playwright `_electron`.
2. Secondary: Chromium/Firefox/WebKit **static** smoke on `help.html` only (no IPC).
3. Config is `playwright.config.js` (no TypeScript in repo — skip extra `typescript` dep).
4. Isolated `--user-data-dir` under `test-results/user-data` so we never touch the user’s AppData notes.
5. Windows: `npx playwright install` **without** `--with-deps` (Debian packages).

## Iteration log

### Iteration 1 — Findings
- 16/17 pass. Fail: `scrollable-region-focusable` on `help.html` `<main>` (overflow-y: auto, not keyboard-focusable).
- Hypothesis: add `tabindex="0"` on `<main>` so keyboard users can scroll the cheat sheet.
- Did **not** weaken the axe test.

### Iteration 2 — Verify
- `npx playwright test`: **17 passed** (30.9s) electron + chromium + firefox + webkit + visual + a11y.
