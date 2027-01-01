# OpenUltron live transcription notes

Reference clone: `https://github.com/codeWithNitish01/OpenUltron` at commit
`881ddba` (`C:\Users\rishu\Desktop\OpenUltron` locally). These notes record
how OpenUltron hears speech, breaks/handles chunks and writes live text, and
how AI-StickyPad adapts the same behaviour to its offline faster-whisper
engine.

## 1. OpenUltron's two "ears" paths

### A. Browser ears (live typing while speaking)

File: `frontend/src/pages/UltronPage.tsx` (`startRecognition`, around lines
847-963).

- Creates one `SpeechRecognition` / `webkitSpeechRecognition` session with
  `continuous = true` and `interimResults = true`; `lang` comes from settings.
- `onresult` walks `e.results` from `e.resultIndex`:
  - `isFinal` segments are appended to a local `final` string;
  - non-final segments are appended to `interim`.
- Every result builds the full provisional sentence
  `stripEcho((final + " " + interim).trim())` and writes it to React state
  `heardLive`. The HUD renders that state as one live line
  (`“{heardLive}”`, `aria-live="polite"`) — it is **replaced**, not appended
  delta by delta.
- A `pauseMs` timer is reset on every result (`clearTimeout(timer)` then
  `setTimeout(commit, pauseMs)`). When the speaker stops for `pauseMs`:
  - the full `final + interim` text is committed (`heardRef.current(said)`),
  - `final` / `interim` and `heardLive` are cleared,
  - echo checks (`isEcho`, `stripEcho`) and a speaker-voice check run first.
- Short breathing pauses therefore do not split a sentence; words keep
  accumulating until the pause timer expires.
- `onerror`/`onend` handle `network` / `not-allowed` errors, retry with
  backoff, and fall back to the local Whisper ears when browser recognition
  cannot start.
- Barge-in: incoming live text stops the assistant while it is speaking.

### B. Local Whisper ears (works offline, writes during pauses)

Files: `frontend/src/lib/utterance.ts`,
`frontend/src/pages/UltronPage.tsx` (VAD loop around lines 1836-1864), and
`src/ultron/ultron_desktop.py` (`_loop`/`_hear`, around lines 814-940).

- The mic stream feeds a PCM ring buffer (`RING_S = MAX_UTTERANCE_MS/1000 + 2`
  seconds) through a `ScriptProcessor`.
- Once per animation frame the loop measures mic RMS and compares it with an
  adaptive noise floor (`floor = floor * 0.98 + min(level, 0.05) * 0.02`) and
  a sensitivity threshold (`THRESHOLDS = [0.035, 0.026, 0.018, 0.012, 0.008]`,
  using `max(threshold, floor * 3)`).
- Utterance start needs `ONSET_MS = 120` ms above threshold (debounce). The
  clip starts `PRE_ROLL_S = 0.5` s before the trigger in the ring buffer so
  the soft start of the first word is kept.
- While loud: `belowSince` is reset, and the in-progress draft is cancelled
  (`draftRef.current = null`) because the speaker started talking again.
- After `DRAFT_MS = 300` ms of quiet, one draft transcription runs on the
  ring-buffer slice from `speechFrom` to now (whole utterance so far). The
  draft is tagged with `soundsFinished(text)`.
- `soundsFinished` (`utterance.ts`): true when text ends with sentence
  punctuation (periods, question/exclamation marks, ellipsis, and
  language-specific sentence marks such as the Devanagari danda) and not an
  ellipsis or a trailing
  unfinished/stop word (`and`, `or`, `because`, `to`, and their equivalents
  across languages).
- The utterance finishes when quiet exceeds:
  - `finishedPauseMs(pauseMs) = max(500, pauseMs * 0.4)` if the draft reads
    as a finished sentence;
  - the full `pauseMs` (default 1600 ms) otherwise;
  - or `MAX_UTTERANCE_MS = 20000` ms.
- Transcriptions run `oneAtATime()` so there is never more than one draft
  request in flight. A draft is not committed as final while the speaker is
  still talking.
- The desktop app's local ears use a simpler RMS/6-frame (0.48 s) silence
  gate and reject a tiny hallucination regex
  (`thank you|thanks for watching|you|bye|...|okay`) before sending text.

### How OpenUltron breaks/handles chunks

- Browser path: the recognizer itself produces `final` and `interim`
  segments; there is no manual sample chunking. `final` + `interim` are
  concatenated into one full provisional string and replaced on every
  `onresult`.
- Local path: audio is cut at utterance boundaries using RMS/VAD, with a
  pre-roll; during a short pause the whole ring slice is decoded as a draft,
  and only the pause threshold decides commit. No overlapping fixed chunks.

## 2. AI-StickyPad before this change

- `stt/utils/streaming.py` cut an utterance into overlapping windows
  (`1.2 s` window, `0.75 s` step, first cut `0.55 s`) and appended only
  `merge_overlap` deltas.
- `note.html` rendered `stt:chunk` deltas permanently into the editor and
  ignored `stt:partial` for the editor (dock only). The fake "live typing"
  was just a CSS delayed fade-in (`step = 170 ms` per word) on already-final
  text.
- `stt:final` only decoded the remaining tail and kept accumulated chunk
  text, so any bad/duplicated live chunk stayed in the final note until the
  background refine pass.

## 3. Behaviour implemented in AI-StickyPad

The app stays fully offline (no cloud speech): Electron exposes
`webkitSpeechRecognition`, but without Google API keys it fails immediately
with `error: network` (verified in this repo's Electron 33 runtime), so the
local faster-whisper pipeline is used for both live and final text.

### Engine (`stt/engine.py`, `stt/call.py`, `stt/utils/streaming.py`)

- Faster overlapping live cadence: `LIVE_WINDOW_S = 1.1`, `LIVE_STEP_S =
  0.6`, `FIRST_CUT_S = 0.4` (still env-overridable with `STT_LIVE_*`).
- During an utterance the live model emits overlapping chunks; the engine
  still emits `chunk` deltas plus `partial` with the full provisional
  utterance text.
- On pause / VAD end, the final pass now re-decodes the **whole utterance**
  (up to `MAX_UTTERANCE_S = 20 s`) with the live model and emits `final` as
  one coherent sentence, replacing the provisional chunks (OpenUltron's
  pause-time whole-clip decode).
- The background quality pass (`refine`) still re-decodes the full utterance
  with the quality model and rewrites the same block if it differs.
- Works for both `Dictation` and dual-channel `CallSession` (mic + loopback),
  with `ch:utt` keeping the two channels independent.

### Note rendering (`note.html`)

- One live block per `ch:utt`; `stt:partial` is now rendered into the editor
  by **replacing** that block's text with the full provisional string (the
  `heardLive` pattern), never by blind-appending deltas.
- If the new snapshot starts with the previous text, only the fresh tail
  words get the pending→solid micro-fade (35 ms/word); if the recognizer
  revises earlier words, the whole draft is redrawn in place.
- `stt:final` replaces the draft with the clean whole-utterance decode;
  `stt:refine` rewrites the same block. Committed/final HTML contains no
  `.stt-word` spans.
- `stt:chunk` remains as a 40 ms fallback: it applies the delta only when no
  full `stt:partial` snapshot arrives immediately after it.
- Undo is pushed once per utterance (when its first block is created), not
  once per partial/chunk, so undo removes the whole utterance.

## 4. Verification

- `python stt/engine.py --file <speech.wav> --language auto --model tiny
  --chunked`: live chunks fire while feeding; `final` is now a coherent
  whole-utterance decode; `refine` follows.
- Electron Playwright test `verify-v9-livetype.js`: partial snapshot types
  live, grows in place, revises in place, final replaces without duplicates or
  leftover spans, refine updates the same block, delta fallback works, one
  undo per utterance, and mic/system chunks stay in separate blocks.
