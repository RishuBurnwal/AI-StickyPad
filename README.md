# AI-StickyPad

**Always-on-top desktop sticky notes for Windows — with AI, vision, offline voice dictation and dual-channel call transcription.**

Built with Electron and faster-whisper. Notes stay on your desktop, AI calls use your own provider keys, and speech recognition runs fully offline on CPU.

[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4?logo=windows&logoColor=white)](#requirements)
[![Electron](https://img.shields.io/badge/Electron-33-47848F?logo=electron&logoColor=white)](https://www.electronjs.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Author](https://img.shields.io/badge/GitHub-RishuBurnwal-181717?logo=github&logoColor=white)](https://github.com/RishuBurnwal)

**Repository:** https://github.com/RishuBurnwal/AI-StickyPad

---

## Table of contents

- [Highlights](#highlights)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Launcher menu (`main.py`)](#launcher-menu-mainpy)
- [Features](#features)
- [AI setup](#ai-setup)
- [Voice dictation and call transcription](#voice-dictation-and-call-transcription)
- [Global hotkeys](#global-hotkeys)
- [Building installers](#building-installers)
- [Updating from GitHub](#updating-from-github)
- [Project structure](#project-structure)
- [Data and storage](#data-and-storage)
- [Troubleshooting](#troubleshooting)
- [Documentation](#documentation)
- [License](#license)

---

## Highlights

| Area | What you get |
| --- | --- |
| **Notes** | Always-on-top windows, rich text, images, 7-colour palette + custom colours, line numbers, autosave, undo/redo, history |
| **Default note** | Pinned first note that remembers its size and position, cannot be deleted and never duplicates |
| **AI** | Ask questions, generate documents, rewrite or edit specific lines — with any OpenAI-compatible, Gemini or Anthropic model |
| **Vision** | Attach or paste images; they are sent as real pixels to vision-capable models |
| **Voice** | Offline Hindi / Hinglish / English dictation with live chunk streaming and background refinement |
| **Call mode** | Transcribe both sides of Zoom / Meet / WhatsApp calls into separate speaker-labelled lines, with session recordings and audio-synced playback highlighting |
| **Desktop control** | Global hotkeys, click-through mode, bar and per-note timers, hide/show all notes |
| **Updates** | Built-in GitHub updater that hash-verifies every file and rewrites only what changed |

---

## Requirements

- **Windows 10 or 11** (x64)
- **Node.js 18+** with npm
- **Python 3.10+** with pip (only for offline speech recognition)
- Internet access for AI features and the initial dependency download

---

## Quick start

```bat
git clone https://github.com/RishuBurnwal/AI-StickyPad.git
cd AI-StickyPad
python main.py
```

Press **Enter** (or choose **1**) to start the app. On a fresh clone, choose **2** once to install all Node packages, Python speech packages and speech models.

You can also double-click **`Sticky Notes.vbs`** to launch without a console window. Only one copy runs at a time.

A compact dark control bar appears in the top-right corner. It is the home base for new notes, AI, history, voice, timers and settings.

---

## Launcher menu (`main.py`)

`main.py` is the single entry point for running, installing, updating and building the app.

| Option | Action |
| --- | --- |
| **1** | Run the app directly — starts Electron immediately, no repeated dependency checks (default on Enter) |
| **2** | Full setup — installs npm packages, Python speech packages (`numpy`, `faster-whisper`, `silero-vad`, `sounddevice`, `soundcard`), the `small` speech model and Silero VAD, then verifies the runtime |
| **3** | Update from GitHub — downloads the latest tree, compares SHA hashes and rewrites **only** changed or missing files (each download is hash-verified before writing) |
| **4** | Build the NSIS installer into `output/` |
| **5** | Build the portable EXE into `output/` |
| **0** | Exit |

The updater reads the repository URL from your local git `origin` remote (falling back to `https://github.com/RishuBurnwal/AI-StickyPad.git`) and stores its last-known state in `.update-state.json`.

> **Note:** Option 3 treats GitHub as the source of truth. Commit and push local changes before updating, otherwise uncommitted edits to tracked files will be replaced.

---

## Features

### Notes

- Always-on-top notes; turn the pin off to use a normal window
- Drag the top strip to move, drag any edge or corner to resize
- Rich text: bold, italic, underline, strike, highlights, font sizes (`Aa`, `Ctrl+B`, `Ctrl+H`, `Ctrl` + mouse wheel)
- Images via file picker, paste or drag-and-drop
- 7 preset colours, custom background and text colours, and random colours
- Title field names the window and exported files
- Line-number gutter aligned to each line
- Instant autosave of live Markdown to `Notes/live/<id>/note.md` (with `img/` alongside)
- **Default note** with a `Default` badge and lock: restores at the same size and place, cannot be deleted, never duplicates on restart
- Notes switcher in the header, history pin/reorder, and two-step delete
- Undo / redo (`↶` `↷`) for typing and AI results

### AI assistant

Open the AI panel with `✦` on the bar or a note, or press `Ctrl+Alt+Y`. Every request goes to the configured cloud provider; an offline draft is never written unless **Offline fallback** is explicitly enabled in Settings.

| Request type | Behaviour |
| --- | --- |
| Question on a non-empty note (`What is 2+2?`, `explain this`) | **Answer mode** — the reply is appended below the note after a horizontal rule |
| Generation (`write a haiku`, `draft a leave mail`, empty note) | **Document mode** — the generated text replaces the note (undoable) |
| Rewrite or targeted edit (`shorten line 2`, `summarize`) | **Rewrite / lines mode** — replaces the note or only the cited lines |

- **Soul** — system prompt prepended to every request. Edit it in **AI → Settings → Soul** (`Notes/Prompt/soul/Soul.md`) or add extra `.md` files there.
- **Skills** — reusable prompts stored under `Notes/Prompt/skills/`. Built-in skills include Summarize, Action items, Rewrite clearly, Draft reply and Translate Hindi.
- **Models manager** — ready profiles for OpenAI (ChatGPT), Gemini, Anthropic (Claude), Groq, NVIDIA NIM and Perplexity, plus custom OpenAI-compatible, Anthropic and Gemini endpoints. Supports live **Fetch models**, context window, max output, thinking effort and image capability per profile.
- **Custom prompt** — `Enter` sends, `Ctrl+Enter` inserts a new line; unsent drafts survive clicking outside.
- **Vision** — images are sent as real pixels (Gemini `inlineData`, OpenAI `image_url`); Markdown image references in replies are reloaded into the note.
- **Transparency** — the status line reports the provider, model and latency; API errors are shown instead of silently producing fake drafts.

### Export

Save notes as Markdown, PDF, JSON, HTML or plain text under `Notes/saved/<format>/`. Saving the same title overwrites the same file instead of creating duplicates, and identical files are skipped.

### Click-through and timers

- `Ctrl+Alt+T` makes notes click-through while the bar stays interactive
- Bar timer and per-note timers use wall-clock deadlines and survive restarts

---

## AI setup

API keys are stored in `.env` at the project root (never committed; see `.env.example`). You can also manage and test keys from **AI → Settings → Keys**.

| Provider | Environment variable | Default model |
| --- | --- | --- |
| Google Gemini | `GEMINI_API_KEY` | `gemini-2.5-flash` (alternatives: `gemini-flash-lite-latest`, `gemini-2.0-flash`) |
| Anthropic (Claude) | `ANTHROPIC_API_KEY` | `claude-sonnet-4-5` |
| Groq | `GROQ_API_KEY` | `llama-3.1-8b-instant` |
| NVIDIA NIM | `NVIDIA_API_KEY` | `nvidia/nemotron-3.5-lightning-30b-a3b` (alternatives: `z-ai/glm-5.3-flash`, `qwen/qwen4-35b-a3b`, `google/gemma-3-4b-it`) |
| OpenAI | `OPENAI_API_KEY` | `gpt-4o-mini` |
| Perplexity | `PERPLEXITY_API_KEY` | `sonar` |
| Custom (OpenAI-compatible) | `CUSTOM_API_KEY` + base URL, or profile key `MODEL_API_KEY`, `MODEL_API_KEY_2`, … | configured in Settings |

Additional keys can be appended with `_2`, `_3`, `_4` (for example `GEMINI_API_KEY_2`). On auth, rate-limit or model-availability errors the app tries the next configured key or model, then the next provider that has a valid key.

Model profiles are stored in the Electron user data folder (`%APPDATA%\ai-stickypad\`), while secret keys remain in `.env`.

---

## Voice dictation and call transcription

Speech-to-text runs **entirely on your machine** using **faster-whisper** (INT8, CPU) and **Silero VAD**. No GPU, no internet and no cloud service is required.

### One-click install

Open **AI → Dictation → Faster-whisper install** and press **Install faster-whisper**. The installer finds a Python with pip, installs the packages, downloads the models (`small` for refinement, `tiny` for live streaming) and Silero VAD, with progress shown in the UI.

Command-line alternative:

```bat
python stt\setup.py
python stt\setup.py --check
```

Set `STT_PYTHON` if you have multiple Python installations and need to choose a specific interpreter.

### Live transcription & live typing

Voice is processed while you speak using overlapping chunks, with an
OpenUltron-style provisional draft that is replaced in place and committed at
pause:

```text
microphone / loopback frames (16 kHz)
   │
   ├─ Silero VAD (speech start/end, 800 ms pause, 0.24 s preroll, 20 s max)
   │
   ├─ ChunkStream: first cut ~0.4 s → 1.1 s window, 0.6 s step (0.5 s overlap)
   │
   ├─ LIVE pass   : faster-whisper live model → emits `chunk` delta + `partial` full draft
   │                (note.html replaces the utterance's live block, never blind-appends)
   ├─ FINAL pass  : whole utterance re-decoded at pause → replaces the draft with one clean sentence
   └─ REFINE pass : background quality model corrects the same block if it differs
```

- During speech the draft updates live; corrections rewrite earlier words in place, and fresh words fade from translucent to solid at roughly speaking speed
- On pause/VAD end the full utterance is decoded once and replaces the draft; the final/refine HTML has no live-only spans
- Undo is one entry per utterance, not per partial chunk
- **Auto-detect** re-checks every phrase instead of locking to the first guess, so switching between Hindi, Hinglish and English works mid-sentence. Hindi stays in Devanagari, code-switched English stays Latin, and pure English is never word-by-word converted. `Hindi / Hinglish` forces the Hindi+Hinglish prompt; `English` forces English
- Event protocol: `stt:partial`, `stt:chunk`, `stt:final` and `stt:refine` forwarded through the preload allowlist to `note.html` (`stt:chunk` is a fallback when no `partial` follows)
- Blocks are keyed `ch:utt` (channel + utterance), so microphone and system audio never overwrite each other
- Tunables: `STT_LIVE_MODEL` (defaults to the selected model, so quality and live match), `STT_MODEL` (default `small`), `STT_LIVE_WINDOW_S=1.1`, `STT_LIVE_STEP_S=0.6`, `STT_FIRST_CUT_S=0.4`, `STT_REFINE_MAX_S=15`
- Design notes from the OpenUltron reference: [`docs/OPENULTRON_LIVE_STT_NOTES.md`](docs/OPENULTRON_LIVE_STT_NOTES.md)

### Dictation

Tap `🎤` on any note and speak; tap again to stop. Mode and language are configured under **bar → 🎙 → Dictation** (defaults: both sides, auto-detect). Starting to speak while an AI answer is in flight cancels the request immediately (barge-in).

### Call mode (PU + SU)

Set **Dictation → Listener = Both sides** (or **Only speaker**) and start dictation on a note. Two independent channels run simultaneously:

- **PU (Primary User)** — your microphone (default label **User**)
- **SU (Secondary User)** — the far side of the call, captured digitally from the system mixer via WASAPI loopback (`soundcard`)

Each line is inserted with a coloured speaker label. Rename speakers, change their colours and configure a cue phrase under **AI → Speakers**.

Every **Rec** press saves audio in the note's own folder `Notes/live/<note id>/`:

- `<Note title>.wav` — the recording, matching the listener mode: **Only mic (PU)** records only the microphone, **Only speaker (SU)** records only the speaker loopback, and **Both sides** records mic + speaker mixed together
- `<Note title>.transcript.md` — timestamped, speaker-labelled lines

Starting recording on the same note again later appends the new audio chunks and transcript lines to the same files instead of overwriting the earlier recording.

### Synced playback highlighting

Each finalised utterance records its start/end position in the note WAV (`data-seg-start` / `data-seg-end`). Press **Play** on the note's player and the transcript follows the audio:

- **Future** phrases are translucent
- Exactly **one active phrase** is highlighted at a time, even when utterance timings overlap slightly; its **current word** is highlighted while the phrase advances in sync with `currentTime` (so a wrapped phrase never draws two highlighted lines at once)
- **Past** phrases stay fully solid
- The note auto-scrolls to keep the highlighted word/phrase visible
- During live recording, only the utterance currently being spoken animates translucent→solid; other lines settle to solid so two lines never highlight together
- Timings are cumulative across appended sessions, so earlier and later recordings all sync against the same WAV; playback styling is stripped before saving note HTML

### Deleting a note and its recording

Closing/deleting a note removes its `Notes/live/<id>/` folder, including `<title>.wav` and `<title>.transcript.md`; only the Markdown copy in `Notes/history/` remains. Restoring from History therefore restores the note text, not its audio. Deleting that History entry or emptying the Recycle Bin removes the history copy too.

---

## Global hotkeys

| Hotkey | Action |
| --- | --- |
| `Ctrl+Alt+M` | New note |
| `Ctrl+Alt+H` | Hide / show all notes |
| `Ctrl+Alt+T` | Toggle click-through mode |
| `Ctrl+Alt+B` | Hide / show the control bar |
| `Ctrl+Alt+D` | Open history |
| `Ctrl+Alt+Y` | Open the AI window |
| `Ctrl+Alt+/` | Open the cheat sheet |

Hotkeys avoid AltGr letter combinations used by Latvian keyboards. The cheat sheet is also available from the `?` button on the bar.

---

## Building installers

Build from the launcher menu (**4** for the NSIS installer, **5** for the portable EXE) or directly with npm:

```bat
npm install
npm start
npm run dist
npx electron-builder --win nsis
```

`main.py` writes both build targets into `output/` at the project root:

- `output/AI-StickyPad Setup <version>.exe` — NSIS installer (custom install directory allowed)
- `output/AI-StickyPad <version>.exe` — portable executable

---

## Updating from GitHub

Choose **3** in `main.py`:

1. Fetches the latest tree from the repository's `origin` remote (GitHub API).
2. Compares each remote file's git blob SHA against the local file (normalising CRLF/LF for text files).
3. Downloads only files that changed or are missing.
4. Verifies every download's hash before writing, and writes atomically via temporary files.
5. Records the last synced state in `.update-state.json`.

If nothing changed, the updater reports **Already up to date** and leaves all files untouched.

---

## Project structure

```text
AI-StickyPad/
├─ main.py                 Launcher menu: run, install, GitHub updater, build installer/portable
├─ main.js                 Electron main process: windows, IPC, AI providers, STT host, recordings
├─ preload.js              Role-based IPC allowlist for note / bar / ai / history / help
├─ note.html               Note UI: editor, AI popup, live transcription blocks, dictation
├─ bar.html                Control bar UI
├─ ai.html                 AI window: Settings, Models, Keys, Speakers, Dictation, install card
├─ help.html               Cheat sheet
├─ history.html            History window
├─ timer-core.js           Shared timer logic
├─ Sticky Notes.vbs / .cmd Windows launchers
├─ docs/                   Project documentation
├─ stt/
│  ├─ engine.py            faster-whisper sidecar: VAD, ChunkStream, Dictation, self-test
│  ├─ call.py              Dual-channel call session (mic PU + loopback SU)
│  ├─ setup.py             One-click dependency and model installer
│  ├─ requirements.txt
│  ├─ utils/               Preprocessing, chunking, streaming merge, grammar fix, recording
│  └─ models/              Downloaded speech models (git-ignored)
├─ Notes/                  Live notes, prompts, saved exports, history, recordings (git-ignored)
├─ output/                 Built installers and portable EXEs (git-ignored)
├─ .env.example            Template for API keys
└─ package.json            Electron app manifest and build configuration
```

---

## Data and storage

| Location | Contents |
| --- | --- |
| `Notes/live/<id>/note.md` + `img/` | Live autosaved notes and images |
| `Notes/live/<id>/<title>.wav` + `.transcript.md` | Per-note recording (mic / speaker / mixed) and transcript; removed when the note is deleted |
| `Notes/Prompt/soul/` | Soul system prompt |
| `Notes/Prompt/skills/` | Reusable AI skills |
| `Notes/saved/<format>/` | Exported notes |
| `Notes/history/` | Copies of deleted notes |
| `Notes/Recordings/<name + time>/` | Legacy per-channel call recordings (older versions; new recordings live beside each note) |
| `stt/models/` | Speech models downloaded by setup (never committed) |
| `.env` | API keys (never committed) |
| `%APPDATA%\ai-stickypad\` | Electron window and settings store |

---

## Troubleshooting

| Problem | Solution |
| --- | --- |
| `Electron is not installed yet` | Run `python main.py` and choose **2** (Install everything) once |
| `API key rejected (invalid or revoked)` | Create a new key with the provider and add it under **AI → Settings → Keys**, then press **Test** |
| `Model gone or unavailable (HTTP 410)` | The provider removed that model; pick a live model with **Fetch models** or use the automatic alternatives |
| `fetch failed` / `Could not reach the AI provider` | Check network, DNS, proxy settings or the custom base URL |
| No text while speaking | Check **AI → Dictation → Faster-whisper install**, then run `python stt\setup.py --check` |
| Updater replaced local edits | The updater treats GitHub as the source of truth; commit and push changes before running option **3** |

---

## Documentation

Additional documentation lives in [`docs/`](docs/):

- [`docs/AGENTS.md`](docs/AGENTS.md), [`docs/CLAUDE.md`](docs/CLAUDE.md), [`docs/GEMINI.md`](docs/GEMINI.md) — agent and contributor notes

---

## License

Released under the **MIT License** — see [`LICENSE`](LICENSE).

Anyone is free to use, copy, modify, merge, publish, distribute, sublicense and sell copies of this software, **including for commercial purposes**, provided the copyright notice and permission notice are included in all copies or substantial portions of the software. The software is provided "as is", without warranty of any kind.

MIT © [RishuBurnwal](https://github.com/RishuBurnwal)
