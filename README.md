# AI-StickyPad

Always-on-top desktop sticky notes for Windows with **AI rewrite / questions / generation**, **vision**, **global hotkeys**, **click-through mode**, **timers**, and **offline voice dictation + dual-channel call transcription** powered by faster-whisper. Built on Electron.

**Author:** [RishuBurnwal](https://github.com/RishuBurnwal)
**Repo:** https://github.com/RishuBurnwal/AI-StickyPad

---

## Launching

Double-click **`Sticky Notes.vbs`** in this folder (no console window). Only one copy runs at a time. First time: `npm install`, then `npm start` or the VBS launcher.

Quit with the red `✕` on the control bar. To start with Windows: `Win+R` → `shell:startup` → drop a shortcut there. A small dark bar sits in the top-right. That bar is home base.

---

## Features

### Notes
- Always-on-top notes (pin off = normal window), drag the top strip to move, drag any edge/corner to resize
- Rich text: bold, italic, underline, strike, highlights, font size (`Aa`, `Ctrl+B`, `Ctrl+H`, Ctrl+wheel)
- Pictures: file picker, paste, drag-and-drop
- 7-colour palette; title field names the window and exported files
- Line-number gutter (Notepad++ style: unselectable, aligned to each line)
- Instant autosave of live markdown to `Notes/live/<id>/note.md` (+ `img/`)
- **Default note**: the first note has a `Default` badge and a lock. It always reopens at the same size and place, cannot be deleted, and never duplicates on restart. `＋` makes normal notes you can delete
- Undo / redo (`↶ ↷`) for typing and AI applies; two-step delete; History (`Ctrl+Alt+D`)

### AI (`✦` on the bar or a note, or `Ctrl+Alt+Y`)

Every AI action calls the **cloud API** (Gemini, Groq, NVIDIA NIM, OpenAI, Perplexity or a custom OpenAI-compatible endpoint). An offline draft is **not** written unless you explicitly turn on **Offline fallback** in Settings.

Three request modes:

| Request | What happens |
| --- | --- |
| Question on a non-empty note (`What is 2+2?`, `explain this`, `kya hai?`) | API is called in **answer mode**. The answer is appended below the note after a `---` rule; the note is kept. |
| Generation (`write a haiku`, `draft a leave mail`, empty note) | API is called in **document mode**. The generated document replaces the note (undoable with `↶`). |
| Rewrite / cite lines (`shorten line 2`, `summarize`) | API is called in **rewrite** or **lines** mode. The reply replaces the note or only the cited lines. |

- **Soul** — always prepended to every request. The default Soul defines the assistant identity, language matching (English/Hindi/Hinglish), question answering, document writing, fact-preserving editing, image-path safety and privacy rules. Edit it in **AI → Settings → Soul** (`Notes/Prompt/soul/Soul.md`) or add extra `.md` files there.
- **Skills** — reusable prompts (folder `skills`). Built-in skills ship ready and are editable/deletable: **Summarize**, **Action items**, **Rewrite clearly**, **Draft reply**, **Translate Hindi**.
- **Models manager** — **AI → Settings → Models** ships ready profiles for **ChatGPT** (OpenAI), **Gemini**, **Claude** (Anthropic), **Groq**, **NVIDIA NIM** and **Perplexity**. Click **Use** to activate one, or **Edit** to change its name, model ID, API key, base URL, context window, max output, thinking effort and image support. **+ Add model** creates any OpenAI-compatible, Anthropic or Gemini endpoint. Inside the editor, **Fetch models** loads live model IDs from the provider, the model dropdown filters as you type, and you can type a custom model ID and press **Save model**. The key is stored in `.env` and shown only masked; **Remove saved key** deletes it.
- **Custom prompt** — **Enter** sends, **Ctrl+Enter** new line, unsent draft survives clicking outside.
- Images are sent as **real pixels** (Gemini `inlineData` / OpenAI `image_url`); markdown `![name](img/file)` in the reply reloads the file in the note.
- The status line shows exactly which provider/model answered, e.g. `Done via gemini/gemini-2.5-flash in 1204 ms (answer added below the note)`.
- API failures are shown as real errors. The note is **not** changed when the API fails (with Offline fallback off).

#### API flow

```
note.html  ✦ prompt / skill
   │  window.api.invoke('ai:run', { prompt })
   ▼
main.js  ipcMain.handle('ai:run')
   ├─ build prompt: soul + note context + images + USER_TASK
   ├─ mode: lines | answer | document | rewrite
   ├─ aiChat(provider, model)
   │     ├─ keys: PROVIDER_API_KEY, _2, _3, _4  → next key on auth/429/5xx
   │     └─ models: chosen model → provider alts on 404/410/429/5xx
   ├─ aiChatWithFallback(autoFallback)  → next provider that has a key
   ├─ offline draft ONLY if offlineFallback === true
   └─ returns { ok, html, markdown, mode, usedProvider, usedModel, latencyMs }
   ▼
note.html  applyAiResult()  (append for answer, replace for document/rewrite)
```

#### API keys

Keys live in `.env` at the project root (never committed). Manage them in **AI → Settings → Keys** and test with **Test**.

| Provider | Env variable | Default model (Dec 2026) |
| --- | --- | --- |
| Google Gemini | `GEMINI_API_KEY` | `gemini-2.5-flash` (alts: `gemini-flash-lite-latest`, `gemini-2.0-flash`) |
| Anthropic (Claude) | `ANTHROPIC_API_KEY` | `claude-sonnet-4-5` |
| Groq | `GROQ_API_KEY` | `llama-3.1-8b-instant` |
| NVIDIA NIM | `NVIDIA_API_KEY` | `nvidia/nemotron-3.5-lightning-30b-a3b` (alts: `z-ai/glm-5.3-flash`, `qwen/qwen4-35b-a3b`, `google/gemma-3-4b-it`) |
| OpenAI | `OPENAI_API_KEY` | `gpt-4o-mini` |
| Perplexity | `PERPLEXITY_API_KEY` | `sonar` |
| Custom (OpenAI-compatible) | `CUSTOM_API_KEY` + base URL, or a Models profile key (`MODEL_API_KEY`, `MODEL_API_KEY_2`, …) | set in Settings |

Saved model profiles live in the app store (`%APPDATA%\ai-stickypad\`), with keys kept in `.env`. A profile can use any protocol listed above and overrides the legacy quick provider switch while active.

Notes:
- Extra keys: append `_2`, `_3`, `_4` (e.g. `GEMINI_API_KEY_2`).
- Old NVIDIA default `meta/llama-3.1-8b-instruct` is gone from NVIDIA's live model list (HTTP 410); the current default + model alternatives are tried automatically.
- If every configured key is rejected, the app now shows the provider's error (e.g. `API key rejected... Provider said: API key not valid`) instead of silently writing a fake offline draft.

### Export (`💾`)
Markdown, PDF, JSON, HTML, plain text under `Notes/saved/<format>/`. **Same title overwrites the same file** — no `Note (2).md` spam. Identical files are skipped.

---

## Ultron-style chunk streaming (voice → note live)

Voice is processed **while you speak**, in overlapping chunks, like the Ultron pipeline:

```
microphone / loopback frames (16 kHz)
   │
   ├─ Silero VAD (speech start / end, 800 ms pause ends an utterance, 0.24 s preroll, 20 s max)
   │
   ├─ ChunkStream: overlapping windows
   │     first cut ~0.7 s ──► 1.4 s window, 0.9 s step (0.5 s overlap)
   │
   ├─ LIVE pass   : faster-whisper tiny  → emits `chunk` (new words) + `partial`
   │                text appears in the note immediately (~0.6–0.9 s per chunk)
   │
   ├─ FINAL pass  : remaining tail cut → merged with previous chunks (exact + fuzzy overlap)
   │                NO words are lost on long utterances; emits `final`
   │
   └─ REFINE pass : background faster-whisper small on the full utterance
                    replaces the same block with a corrected sentence (`refine`)
```

- **Ultron comparison:** Ultron ends an utterance on a 1.6 s pause and re-reads a growing tail. AI-StickyPad uses the same overlap + partial/final/refine design but a shorter **800 ms** pause and incremental chunk-stitch, so text shows up faster in notes (first live words ≈ 1.6 s after speech starts; measured live chunk avg ≈ 0.84 s in the file demo).
- **Auto language** locks to `hi` or `en` from the first confident chunk; Hindi/Hinglish uses a mixed prompt so Hindi stays Devanagari and English stays Latin.
- **Event protocol:** main.js forwards `stt:chunk`, `stt:final`, `stt:refine` (preload allowlist + `note.html`). Note blocks are keyed `ch:utt` (channel + utterance), so mic and system audio never overwrite each other.
- **Tunables** (env or Settings): `STT_LIVE_MODEL` (default `tiny`), `STT_MODEL` (quality refine, default `small`), `STT_LIVE_WINDOW_S=1.4`, `STT_LIVE_STEP_S=0.9`, `STT_FIRST_CUT_S=0.7`, `STT_REFINE_MAX_S=15`.

### Offline dictation (`🎤` on a note)

Speech-to-text runs **entirely on your machine** — Hindi, Hinglish (code-switched) and English, no internet, no GPU, no cloud. Tap `🎤` on any note → speak (tap again to stop). Mode & language live on **bar → 🎙 → Dictation tab** (defaults: both sides + auto-detect). While an AI answer is in flight, starting to speak **cancels it instantly** (barge-in).

**One-click install:** open **AI (✦) → Dictation tab → Faster-whisper install** and press **Install faster-whisper** once. It finds a Python with pip, installs the packages, downloads the models (default `small` + live `tiny`) and the Silero VAD file, with live progress. CLI alternative:

```bat
python stt\setup.py          :: or:  python main.py  →  option 4
python stt\setup.py --check  :: verify deps + models
```

`STT_PYTHON` points at the interpreter that has the dependencies if you have several.

### Call mode 📞 — transcribe Zoom / Meet / WhatsApp calls (PU + SU)

Set **bar → 🎙 → Dictation tab → Listener = Both sides** (or Only speaker), then tap `🎤` on a note. Two independent channels run at once:

- **PU (Primary User)** — your microphone (label default **User**)
- **SU (Secondary User)** — far side of the call, captured digitally from the system mixer (WASAPI loopback via `soundcard`), so it works with any call app and never shares a channel with your voice (label default **Speaker**)

Each line lands in the note with a coloured speaker label. **AI → Speakers**: rename PU/SU once (updates every note), per-speaker colours, and one definable user singled out by a cue phrase.

**Meeting / session recording:** with **Session recording** on (Dictation tab, default on), every session saves to `Notes\Recordings\<note name + time>\`:

- `mic.wav` — your voice (PU)
- `speaker.wav` — the other side (SU)
- `transcript.md` — timestamped speaker-labelled lines

Channels are separate at capture time, so the voices never mix in the saved files — no frequency filter is needed.

Engine: **faster-whisper** (INT8, CPU) + **Silero VAD**, MIT-licensed, cached in `stt\models\` (≈150 MB total — see `stt\models\README.md`). The original spec named Moonshine, but Moonshine is English-only ASR, so a Hindi/Hinglish engine meeting "offline + CPU + quantized" was chosen instead.

---

## Faster-whisper demo test

```bat
:: 1) Environment + chunking + model self-test
py -3.14 stt\engine.py --self-test

:: 2) Real speech WAV through the full Ultron-style live chunk pipeline
py -3.14 stt\engine.py --file stt_test.wav --language en --chunked
```

Measured on 2026-12-24 (`stt_test.wav` = 10.77 s English SAPI speech, CPU int8):

| Check | Result |
| --- | --- |
| `--self-test` | ALL PASS (imports, chunking, overlapping live chunks, overlap merge, grammar, VAD, model load + silence) |
| Full-file pass (`small`) | 10767.8 ms audio → 3707.0 ms, RTF 0.344; text exact: "Hello, this is a test of live transcription. Today we discuss the project status and next steps. Please share the report before the meeting ends." |
| Streaming live chunks | 3 utterances, 11 live chunks, chunk avg **838.4 ms**, max 1906.1 ms; tiny live / small refine |
| Background refine | corrected "Hello. This is a test. of live transcript." → **"Hello, this is a test of live transcription."** and "Today we... discuss the project. status n next. steps. Thanks." → **"Today we discuss the project status and next steps."** |
| Dual channel (`call.py`, mic=PU / sys=SU) | texts separated, both sides complete; recorded `mic.wav` = 10.77 s (172284 frames) |
| Auto language | locked to `en` on English audio (live Hindi speech not tested — only English SAPI voices installed) |

Evidence JSON: `memory/evidence/FEATURE-014-*.json` and `FEATURE-013-*.json`.

---

## Click-through & timers

- `Ctrl+Alt+T` — mouse passes through notes; bar stays clickable
- Bar timer + per-note timers (wall-clock deadline, survives restart)

---

## Hotkeys (global)

| Hotkey | Action |
| --- | --- |
| `Ctrl+Alt+M` | New note |
| `Ctrl+Alt+H` | Hide / show all notes |
| `Ctrl+Alt+T` | Click-through |
| `Ctrl+Alt+B` | Hide / show the bar |
| `Ctrl+Alt+D` | History |
| `Ctrl+Alt+/` | Cheat sheet |
| `Ctrl+Alt+Y` | AI window |

Hotkeys avoid Latvian AltGr letters. Cheat sheet: `?` on the bar.

---

## Build

```bat
npm install
npm start
npm run dist
npx electron-builder --win nsis
```

Or `python main.py` (run / portable EXE / NSIS installer). Output is `dist\` as **AI-StickyPad**.

---

## Layout

| Path | What |
| --- | --- |
| `main.js` | Electron main: windows, IPC, AI providers/fallback, STT sidecar host, recordings |
| `preload.js` | Role-based IPC allowlist (note / bar / ai / history / help) |
| `note.html` | Note UI, AI popup/run/apply, live chunk blocks, dictation |
| `ai.html` | AI window: Settings, Speakers, Dictation, install card |
| `stt/engine.py` | faster-whisper sidecar: VAD, ChunkStream, Dictation, `--self-test`, `--file ... --chunked` |
| `stt/call.py` | Dual-channel CallSession (PU mic + SU loopback) |
| `stt/utils/streaming.py` | `ChunkStream` + exact/fuzzy `merge_overlap` |
| `stt/utils/recording.py` | `WavRecorder` for session WAVs |
| `stt/setup.py` | One-click install + `--check` |
| `Notes/live/<id>/note.md` | Instant markdown + `img/` (git-ignored) |
| `Notes/Prompt/soul/` | Soul (every AI call) |
| `Notes/Prompt/skills/` | Reusable skills |
| `Notes/saved/<format>/` | 💾 exports (one file per title) |
| `Notes/Recordings/<name + time>/` | `mic.wav`, `speaker.wav`, `transcript.md` |
| `Notes/history/` | Deleted-note copies |
| `stt/models/` | Speech models downloaded by setup — git-ignored, never shipped |
| `.env` | API keys — never committed |
| `%APPDATA%\ai-stickypad\` | Window + settings store (Electron userData) |

---

## Troubleshooting

- **"API key rejected (invalid or revoked)"** — the key itself is dead; create a new one with the provider, add it under **AI → Settings → Keys**, press **Test**. Other providers are not used for an auth failure on the chosen one unless a valid fallback provider key exists.
- **"Model gone or unavailable (HTTP 410)"** — the provider removed that model; the app tries the current alternatives automatically, and you can pick a live model from **Fetch models**.
- **`fetch failed` / "Could not reach the AI provider"** — network, DNS, proxy, or a wrong Custom base URL.
- **No text while speaking** — check **AI → Dictation → Faster-whisper install** status, and that `.env`-independent local models exist under `stt\models\` (`py -3.14 stt\setup.py --check`).

---

## License

MIT © RishuBurnwal
