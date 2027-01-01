#!/usr/bin/env python3
"""Offline speech-to-text engine for AI-StickyPad.

Pipeline: mic (16 kHz mono) -> light noise suppression -> Silero VAD ->
faster-whisper (INT8, CPU) -> partial/final text events. Hindi, Hinglish
(code-switching) and English all work offline once the models are
downloaded (python stt/setup.py).

Why faster-whisper and not Moonshine (the original spec's pick): Moonshine
is an English-only ASR model — a Hindi/Hinglish Moonshine does not exist.
faster-whisper ships real multilingual models, quantized to INT8, and runs
on any CPU. See stt/models/README.md for sizes and licences.

Sidecar protocol (JSON, one object per line over stdio):

  commands in   {"type":"start","language":"hi","model":"base"}
                {"type":"start","mode":"call","language":"hi","model":"small"}   # dual-channel: mic=PU + loopback=SU
                {"type":"stop"}
                {"type":"state","ai_speaking":true}   # arm barge-in
                {"type":"shutdown"}
  events out    {"type":"ready","model":...,"device":"cpu"}
                {"type":"status","message":...}        # progress notes
                {"type":"vad","speech":true|false}
                {"type":"partial","text":...,"ms":...}
                {"type":"final","text":...,"ms":...,"audio_ms":...}
                {"type":"partial","ch":"mic"|"sys",...} / {"type":"final","ch":...}   # call mode
                {"type":"barge_in"}                    # user spoke over AI
                {"type":"error","message":...,"kind":...}
                {"type":"stopped"}

Human one-shot modes (no Electron needed):
  python engine.py --file recording.wav --language hi
  python engine.py --self-test
  python engine.py --check-runtime    # exit 0 = every dependency imports
"""
from __future__ import annotations

import argparse
import json
import os
import queue

# Two huggingface_hub notices otherwise print on the FIRST model download
# (Xet fallback + Windows symlinks) and look like the engine is broken.
# They are informational; silence them before hub imports anywhere here.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np


def _force_utf8_stdio() -> None:
    """Windows pipes default to the ANSI code page (cp1252); Devanagari text
    would crash every JSON emit with UnicodeEncodeError. Force UTF-8 on all
    standard streams before anything is printed."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


_force_utf8_stdio()

STT_ROOT = Path(__file__).resolve().parent
if str(STT_ROOT) not in sys.path:
    sys.path.insert(0, str(STT_ROOT))

from utils.chunking import Chunker  # noqa: E402
from utils.grammar_fix import fix_text  # noqa: E402
from utils.preprocessing import (  # noqa: E402
    SAMPLE_RATE, VAD_FRAME, SileroVAD, denoise, fit_vad_frames,
)
from utils.recording import WavRecorder  # noqa: E402
from utils.streaming import (  # noqa: E402
    ChunkStream, join_delta, merge_overlap,
)

MODELS_DIR = Path(os.environ.get("STT_MODELS_DIR") or (STT_ROOT / "models"))

# Live tuning. Partials every 0.8 s keep the note feeling live without
# melting the CPU; 0.24 s of pre-roll survives the VAD's reaction time so
# the first word is not clipped; utterances cap at 20 s because whisper's
# own window is 30 s and a pause is a better commit point long before that.
PARTIAL_EVERY_S = 0.28
PREROLL_S = 0.24
MAX_UTTERANCE_S = 20.0
MIN_PARTIAL_S = 0.28

# Biasing the first pass towards Devanagari keeps Hindi words Hindi while
# English words in the same sentence stay Latin — the code-switching case.
LANGUAGE_HINTS = {
    # Whisper has a known failure mode on Hindi: with no prompt it often
    # outputs an English *translation* instead of a Devanagari transcript.
    # A Hindi first prompt pins the output script; the one English word in
    # it keeps code-switched words (market, call) acceptable in Latin.
    "hi": "यह हिंदी और English मिली-जुली बातचीत है।",
}
# Every model id faster-whisper 1.2.x knows, mapped to its Hugging Face repo
# (the local cache folder is models--<owner>--<name>). Kept in sync with
# main.js STT_MODEL_REPOS and stt/setup.py MODEL_REPOS.
MODEL_REPOS = {
    "tiny.en": "Systran/faster-whisper-tiny.en",
    "tiny": "Systran/faster-whisper-tiny",
    "base.en": "Systran/faster-whisper-base.en",
    "base": "Systran/faster-whisper-base",
    "small.en": "Systran/faster-whisper-small.en",
    "small": "Systran/faster-whisper-small",
    "medium.en": "Systran/faster-whisper-medium.en",
    "medium": "Systran/faster-whisper-medium",
    "large-v1": "Systran/faster-whisper-large-v1",
    "large-v2": "Systran/faster-whisper-large-v2",
    "large-v3": "Systran/faster-whisper-large-v3",
    "large": "Systran/faster-whisper-large-v3",
    "distil-large-v2": "Systran/faster-distil-whisper-large-v2",
    "distil-medium.en": "Systran/faster-distil-whisper-medium.en",
    "distil-small.en": "Systran/faster-distil-whisper-small.en",
    "distil-large-v3": "Systran/faster-distil-whisper-large-v3",
    "distil-large-v3.5": "distil-whisper/distil-large-v3.5-ct2",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
}
MODELS = tuple(MODEL_REPOS.keys())
# Default matches stt/setup.py (and main.js) so the one-click installer and
# the engine always use the same model. STT_MODEL can override per machine.
DEFAULT_MODEL = "small"
# The user-picked model drives BOTH live chunks and the final/refine pass.
# (Previously live chunks were forced onto tiny, which made base/small choices
# look bad — tiny mangled Devanagari in every live block.) An explicit
# STT_LIVE_MODEL still overrides for low-end machines.
LIVE_MODEL = os.environ.get("STT_LIVE_MODEL", "")


def log(*args: object) -> None:
    """Diagnostics go to stderr only — stdout is the protocol channel."""
    try:
        print(*args, file=sys.stderr, flush=True)
    except UnicodeEncodeError:
        safe = [str(a).encode("ascii", "replace").decode() for a in args]
        print(*safe, file=sys.stderr, flush=True)


def suppress_prompt_echo(text: str, language: str) -> str:
    """Whisper sometimes parrots the initial prompt back when the audio is
    silence, hum or noise; inserting that into a note would be a lie."""
    key = "hi" if language == "auto" else language
    hint = (LANGUAGE_HINTS.get(key) or "").strip()
    t = (text or "").strip()
    if hint and t and t in hint:
        return ""
    if hint and t:
        # Fragment echo: "यह यह यह बातचीत है।" — every word lifted from the
        # prompt. Real speech always contains words the prompt does not have.
        words = [w for w in t.split() if w.strip("।,.!?")]
        hint_words = {w.strip("।,.!?") for w in hint.split()}
        if words and all(w in hint_words for w in words):
            return ""
    return text


class Transcriber:
    """Lazy wrapper around faster-whisper.

    Two models: a fast live model (tiny) for overlapping streaming chunks and
    the configured quality model (default small) for the background refine
    pass. Loaded once, reused for every call.
    """

    def __init__(self, model_name: str = DEFAULT_MODEL) -> None:
        self.model_name = model_name if model_name in MODELS else DEFAULT_MODEL
        if LIVE_MODEL and LIVE_MODEL in MODELS:
            self.live_model_name = LIVE_MODEL
        else:
            self.live_model_name = self.model_name
        self._model = None
        self._live_model = None
        self.auto_lang = None
        self.last_ms = 0.0

    @staticmethod
    def _downloaded(model_name: str) -> bool:
        if not MODELS_DIR.is_dir():
            return False
        repo = MODEL_REPOS.get(model_name) or f"Systran/faster-whisper-{model_name}"
        prefix = "models--" + repo.replace("/", "--")
        return any(MODELS_DIR.glob(prefix + "*"))

    def _load_named(self, name: str):
        from faster_whisper import WhisperModel

        have_local = self._downloaded(name)
        # With the model already on disk we refuse the network entirely —
        # "offline" must not depend on huggingface.co being reachable.
        kwargs = dict(local_files_only=True) if have_local else dict()
        # faster-whisper prints download progress to stdout, which would
        # corrupt the JSON protocol — route it to stderr while loading.
        real_stdout = sys.stdout
        threads = min(16, max(4, os.cpu_count() or 4))
        try:
            sys.stdout = sys.stderr
            return WhisperModel(
                name,
                device="cpu",
                compute_type="int8",
                download_root=str(MODELS_DIR),
                cpu_threads=threads,
                num_workers=1,
                **kwargs,
            )
        finally:
            sys.stdout = real_stdout

    def load(self) -> None:
        if self._model is None:
            self._model = self._load_named(self.model_name)
        self.load_live()

    def load_live(self) -> None:
        if self._live_model is not None:
            return
        if self.live_model_name == self.model_name:
            if self._model is None:
                self._model = self._load_named(self.model_name)
            self._live_model = self._model
        else:
            self._live_model = self._load_named(self.live_model_name)

    def reset_auto(self) -> None:
        self.auto_lang = None

    def transcribe(self, audio: np.ndarray, language: str = "hi", live: bool = False,
                   beam: int | None = None) -> str:
        if live:
            self.load_live()
            model = self._live_model
        else:
            self.load()
            model = self._model
        # Near-silence short-circuit: tonal hum and faint noise get past the
        # gate but must never reach the model, which hallucinates on them.
        rms = float(np.sqrt(np.mean(np.square(audio)))) if audio.size else 0.0
        if rms < 0.002:
            self.last_ms = 0.0
            return ""

        # Language: explicit hi/en force that language. "auto" re-detects on
        # every pass instead of locking to the first guess — Hinglish speakers
        # switch between Hindi and English mid-conversation, and a first
        # English phrase must not force later Hindi speech through English.
        # The Hindi+Hinglish prompt is safe with auto detection: English audio
        # is still detected as English (tested), while Hindi words stay
        # Devanagari and code-switched English words stay Latin.
        lang_arg = None if language == "auto" else (language if language in ("hi", "en") else None)
        prompt = LANGUAGE_HINTS.get("hi") if language in ("hi", "auto") else None

        t0 = time.perf_counter()
        # Live partials stay beam 1 for latency; background refine uses beam 2
        # (faster than 3, still better than live beam 1); default non-live is 3.
        beam_size = beam if beam in (1, 2, 3, 4, 5) else (1 if live else 3)
        segments, info = model.transcribe(
            audio,
            language=lang_arg,
            beam_size=beam_size,
            best_of=beam_size,
            condition_on_previous_text=False,
            vad_filter=False,
            without_timestamps=True,
            initial_prompt=prompt,
        )
        text = "".join(s.text for s in segments).strip()
        self.last_ms = (time.perf_counter() - t0) * 1000.0
        if language == "auto":
            det = getattr(info, "language", None)
            if det in ("hi", "en"):
                self.auto_lang = det   # last detected language (diagnostics only)
        return text

# ---------------------------------------------------------------------------
# WAV helpers (file mode)
# ---------------------------------------------------------------------------

def read_wav_mono(path: str) -> tuple[np.ndarray, int]:
    """Read a PCM or float WAV as mono float32 at its own sample rate."""
    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        width = w.getsampwidth()
        n = w.getnframes()
        raw = w.readframes(n)

    if width == 2:
        audio = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        audio = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        audio = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"unsupported sample width: {width} bytes")

    if ch > 1:
        audio = audio.reshape(-1, ch).mean(axis=1)
    return np.ascontiguousarray(audio), sr


def resample_linear(audio: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or audio.size == 0:
        return audio
    n_out = int(round(audio.size * dst / src))
    idx = np.linspace(0.0, audio.size - 1.0, n_out)
    left = np.floor(idx).astype(np.int64)
    right = np.minimum(left + 1, audio.size - 1)
    frac = (idx - left).astype(np.float32)
    return (audio[left] * (1.0 - frac) + audio[right] * frac).astype(np.float32)


# ---------------------------------------------------------------------------
# Live dictation state machine
# ---------------------------------------------------------------------------

class Dictation:
    """VAD-gated, chunk-streamed dictation.

    The utterance is cut into overlapping live chunks (fast tiny model) so
    text appears in the note while the user is still speaking. At the end of
    the utterance the remaining audio is transcribed (fast final), then a
    background pass with the quality model corrects that same utterance
    ("refine"). Long utterances never lose text: every chunk is merged into
    one message instead of re-transcribing only the last 1.6 s.
    """

    def __init__(self, emit, language: str = "hi", model: str = DEFAULT_MODEL,
                 transcriber: "Transcriber | None" = None, recorder=None) -> None:
        self.emit = emit
        self.language = language
        self.transcriber = transcriber or Transcriber(model)
        self.recorder = recorder
        self.vad = SileroVAD()
        self.speaking = False
        self.ai_speaking = False
        self._preroll = np.zeros(0, dtype=np.float32)
        self._barge_in_fired = False
        self._frames_since_data = 0
        self.stream = ChunkStream()
        self._state = None
        self._jobs: "queue.Queue" = queue.Queue()
        self._refine_jobs: "queue.Queue" = queue.Queue()
        self._closed = False
        self._worker = threading.Thread(target=self._work, name="stt-live", daemon=True)
        self._refiner = threading.Thread(target=self._refine_work, name="stt-refine", daemon=True)
        self._worker.start()
        self._refiner.start()

    # -- frame loop -----------------------------------------------------------

    def on_frame(self, frame: np.ndarray) -> None:
        if frame is None or frame.size == 0:
            self._frames_since_data += 1
            return
        self._frames_since_data = 0
        if self.recorder is not None:
            self.recorder.write(frame)
        for f in fit_vad_frames(frame):
            for ev in self.vad.push(f):
                if ev["type"] == "start":
                    self._on_speech_start()
                elif ev["type"] == "end":
                    self._on_speech_end()
            if self.speaking:
                self.stream.push(f)
                self._maybe_live()
                if self.stream.buf.size >= MAX_UTTERANCE_S * SAMPLE_RATE:
                    self._finish_utterance()
                    self.emit({"type": "vad", "speech": False, "ch": "mic"})
                    self.vad.reset()
            else:
                keep = int(PREROLL_S * SAMPLE_RATE)
                self._preroll = np.concatenate([self._preroll, f])[-keep:]

    def _on_speech_start(self) -> None:
        self.speaking = True
        self._barge_in_fired = False
        self.emit({"type": "vad", "speech": True, "ch": "mic"})
        utt = self.stream.start_utterance()
        self._state = {"utt": utt, "prev_text": ""}
        if self._preroll.size:
            self.stream.push(self._preroll)
        if self.ai_speaking:
            # The user is talking over the AI — that is a barge-in. One event
            # per utterance; the host decides what "pause" means for it.
            self._barge_in_fired = True
            self.emit({"type": "barge_in"})

    def _on_speech_end(self) -> None:
        self.emit({"type": "vad", "speech": False, "ch": "mic"})
        self._finish_utterance()

    def _maybe_live(self) -> None:
        if self._state is None or self._jobs.qsize() >= 6:
            return   # CPU behind: skip this update instead of falling further behind
        audio = self.stream.next_live_chunk()
        if audio is None:
            return
        self._jobs.put(("live", self._state, audio, self.language))

    def _finish_utterance(self) -> None:
        if not self.speaking:
            return
        self.speaking = False
        state = self._state
        self._state = None
        if state is None:
            return
        audio_ms = self.stream.buf.size * 1000.0 / SAMPLE_RATE
        # Where this utterance sits in the note WAV (includes appended audio
        # from earlier sessions), so playback can highlight its text in sync.
        if self.recorder is not None:
            try:
                rec_end_ms = float(self.recorder.frames) * 1000.0 / SAMPLE_RATE
                state["rec_end_ms"] = round(rec_end_ms, 1)
                state["rec_start_ms"] = round(max(0.0, rec_end_ms - audio_ms), 1)
            except Exception:
                pass
        # Mark the stream finished for bookkeeping, then hand the whole
        # utterance to the final pass. Re-decoding it once gives a coherent
        # sentence instead of accumulated overlapping chunk deltas (some of
        # which are wrong on silence or on a boundary).
        self.stream.final_audio()
        full = self.stream.full_audio(max_s=MAX_UTTERANCE_S)
        if state["prev_text"] or audio_ms >= 400:
            self._jobs.put(("final", state, full, audio_ms, self.language))
        if full.size >= int(0.32 * SAMPLE_RATE) and self._refine_jobs.qsize() < 3:
            self._refine_jobs.put(("refine", state, full, self.language))

    # -- workers --------------------------------------------------------------

    def _apply_text(self, state, raw: str, lang: str) -> str:
        clean = suppress_prompt_echo(fix_text(raw, lang), lang)
        delta = merge_overlap(state["prev_text"], clean)
        if delta:
            state["prev_text"] = join_delta(state["prev_text"], delta)
        return delta

    def _emit_live_delta(self, state, delta: str) -> None:
        if delta:
            self.emit({
                "type": "chunk", "ch": "mic", "utt": state["utt"], "text": delta,
                "ms": round(self.transcriber.last_ms, 1),
            })
        if state["prev_text"]:
            self.emit({
                "type": "partial", "ch": "mic", "utt": state["utt"],
                "text": state["prev_text"],
                "ms": round(self.transcriber.last_ms, 1),
            })

    def _work(self) -> None:
        while True:
            job = self._jobs.get()
            if job is None:
                break
            kind = job[0]
            try:
                if kind == "live":
                    _, state, audio, lang = job
                    raw = self.transcriber.transcribe(denoise(audio), lang, live=True)
                    self._emit_live_delta(state, self._apply_text(state, raw, lang))
                elif kind == "final":
                    _, state, full, audio_ms, lang = job
                    text = state["prev_text"]
                    if full is not None and full.size >= int(0.2 * SAMPLE_RATE):
                        raw = self.transcriber.transcribe(denoise(full), lang, live=True)
                        clean = suppress_prompt_echo(fix_text(raw, lang), lang)
                        if clean:
                            text = clean
                            state["prev_text"] = clean
                    if text or audio_ms >= 400:
                        self.emit({
                            "type": "final", "ch": "mic", "utt": state["utt"],
                            "text": text,
                            "ms": round(self.transcriber.last_ms, 1),
                            "audio_ms": round(audio_ms, 1),
                            "rec_start_ms": state.get("rec_start_ms"),
                            "rec_end_ms": state.get("rec_end_ms"),
                        })
            except Exception as err:
                # One bad job must never kill the worker, or every later
                # utterance would be silently lost.
                log("dictation job failed:", err)

    def _refine_work(self) -> None:
        while True:
            job = self._refine_jobs.get()
            if job is None:
                break
            try:
                _, state, audio, lang = job
                # Never compete with live chunks for CPU while someone is still
                # talking; refine is a background quality pass, not a blocker.
                while not self._closed and (self.speaking or not self._jobs.empty()):
                    time.sleep(0.12)
                if self._closed:
                    continue
                raw = self.transcriber.transcribe(denoise(audio), lang, live=False, beam=2)
                text = suppress_prompt_echo(fix_text(raw, lang), lang)
                final = state["prev_text"]
                if self._closed:
                    continue
                if text and final and text.strip() != final.strip():
                    state["prev_text"] = text
                    self.emit({
                        "type": "refine", "ch": "mic", "utt": state["utt"],
                        "text": text, "ms": round(self.transcriber.last_ms, 1),
                        "rec_start_ms": state.get("rec_start_ms"),
                        "rec_end_ms": state.get("rec_end_ms"),
                    })
            except Exception as err:
                log("refine failed:", err)

    def close(self) -> None:
        # Flush the utterance still in progress (VAD never fires "end" once
        # the stream is gone), let the fast worker drain, then stop quietly.
        if self.speaking:
            self._on_speech_end()
        self._closed = True
        self._jobs.put(None)
        self._refine_jobs.put(None)
        try:
            self._worker.join(timeout=8.0)
            self._refiner.join(timeout=0.3)
        except Exception:
            pass
        if self.recorder is not None:
            self.recorder.close()

# ---------------------------------------------------------------------------
# Mic capture
# ---------------------------------------------------------------------------

class MicStream:
    """sounddevice capture at 16 kHz mono, 512-sample frames.

    The PortAudio callback only pushes to a queue; every expensive thing
    (VAD, whisper) happens on the worker thread so the audio path never
    glitches.
    """

    def __init__(self, on_frame, emit) -> None:
        self.on_frame = on_frame
        self.emit = emit
        self._queue: "queue.Queue[np.ndarray]" = None  # type: ignore[assignment]
        self._stream = None
        self._running = False
        self._thread = None

    def start(self) -> None:
        import queue
        import threading

        self._queue = queue.Queue()
        self._running = True
        self._level_n = 0
        self._level_peak = 0.0
        ready = threading.Event()
        start_err: list = []

        def worker() -> None:
            import numpy as _np
            import sounddevice as sd

            try:
                self._stream = sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="float32",
                    blocksize=VAD_FRAME,
                    callback=self._callback,
                )
                self._stream.start()
            except Exception as err:
                start_err.append(err)
                ready.set()
                return
            ready.set()
            while self._running:
                try:
                    frame = self._queue.get(timeout=0.25)
                except queue.Empty:
                    self.on_frame(None)
                    continue
                arr = _np.asarray(frame, dtype=_np.float32)
                self.on_frame(arr)
                peak = float(_np.sqrt(_np.mean(_np.square(arr)))) if arr.size else 0.0
                self._level_peak = max(self._level_peak, peak)
                self._level_n += 1
                if self._level_n >= 32:
                    live = "audio" if self._level_peak > 0.008 else "silence"
                    self.emit({"type": "status", "message": f"{live} {self._level_peak:.3f} · faster-whisper"})
                    self._level_n = 0
                    self._level_peak = 0.0

        self._thread = threading.Thread(target=worker, name="stt-mic", daemon=True)
        self._thread.start()
        if not ready.wait(8.0):
            self._running = False
            raise RuntimeError(
                "Could not open the microphone in time. "
                "Check that a default input device exists (Settings → Sound)."
            )
        if start_err:
            self._running = False
            err = start_err[0]
            raise RuntimeError(
                f"Could not open the microphone: {err}. "
                "Check that a default input device exists (Settings → Sound)."
            ) from err

    def _callback(self, indata, frames, time_info, status) -> None:
        if status:
            log("mic status:", status)
        self._queue.put(indata[:, 0].copy())

    def stop(self) -> None:
        self._running = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None


# ---------------------------------------------------------------------------
# stdio service
# ---------------------------------------------------------------------------

def stdio_service(model: str = DEFAULT_MODEL) -> int:
    emit_lock = __import__("threading").Lock()

    def emit(obj: dict) -> None:
        with emit_lock:
            try:
                sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
            except UnicodeEncodeError:
                sys.stdout.write(json.dumps(obj, ensure_ascii=True) + "\n")
            sys.stdout.flush()

    dictation: Dictation | None = None
    mic: MicStream | None = None
    language = "hi"
    call = None              # CallSession when running in call mode
    active_record_path = None

    def stop_dictation(report_stopped: bool) -> None:
        nonlocal dictation, mic, call, active_record_path
        had_call = call is not None
        if call is not None:
            call.stop()   # emits recording_done as soon as the note WAV closes
            call = None
        if mic is not None:
            mic.stop()
            mic = None
        if dictation is not None:
            dictation.close()
            dictation = None
            if active_record_path and not had_call:
                try:
                    emit({"type": "recording_done", "path": active_record_path})
                except Exception:
                    pass
        active_record_path = None
        if report_stopped:
            emit({"type": "stopped"})

    # Model load happens before "ready" so the first partial is not slow —
    # but it must NOT block the stdin loop: while loading, a killed host
    # (crash, task-kill) would otherwise leave this process running for
    # minutes as an orphan. Load in a thread; watch stdin here.
    have_local = Transcriber._downloaded(model)
    if have_local:
        emit({"type": "status", "message": "loading model…"})
    else:
        emit({"type": "status", "message": "downloading model (first run)…"})
    load_result = {"error": None}
    warm = Transcriber(model)
    import queue
    cmd_q: "queue.Queue[str | None]" = queue.Queue()

    def _load() -> None:
        try:
            warm.load()
        except Exception as err:
            load_result["error"] = err

    threading.Thread(target=_load, name="stt-model-load", daemon=True).start()
    host_gone = threading.Event()

    def _stdin_watch() -> None:
        # ONE reader. Queue commands during load instead of dropping them
        # (a dropped "start" left the UI on listening with no microphone).
        try:
            for line in sys.stdin:
                cmd_q.put(line)
        finally:
            host_gone.set()
            cmd_q.put(None)

    threading.Thread(target=_stdin_watch, name="stt-stdin", daemon=True).start()

    t0 = time.time()
    while load_result["error"] is None:
        if host_gone.is_set():
            log("host went away during model load; exiting")
            return 0
        if not any(getattr(t, "name", "") == "stt-model-load" and t.is_alive()
                   for t in threading.enumerate()):
            break
        time.sleep(0.2)
    if load_result["error"] is not None:
        emit({"type": "error", "kind": "model",
              "message": f"Model not ready. Run  python stt\\setup.py  first. ({load_result['error']})"})
        return 2
    emit({"type": "ready", "model": model, "device": "cpu"})

    # Warm the heavy imports (torch + Silero ONNX) in the background so the
    # first Rec press does not pay them; failure here is non-fatal.
    def _prewarm_vad() -> None:
        try:
            from utils.preprocessing import SileroVAD
            SileroVAD()
        except Exception as err:
            log("vad prewarm failed:", err)

    threading.Thread(target=_prewarm_vad, name="stt-prewarm-vad", daemon=True).start()

    while True:
        line = cmd_q.get()
        if line is None:
            break
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        mtype = msg.get("type")

        if mtype == "start":
            stop_dictation(False)
            language = msg.get("language", language)
            model = msg.get("model", model)
            if language not in ("hi", "en", "auto"):
                language = "hi"
            record_dir = msg.get("record_dir")
            if not isinstance(record_dir, str) or not record_dir.strip():
                record_dir = None
            record_path = msg.get("record_path")
            if not isinstance(record_path, str) or not record_path.strip():
                record_path = None
            active_record_path = record_path
            warm.reset_auto()   # fresh language auto-detection per session
            if msg.get("mode") == "call":
                # Dual-channel: mic = PU (primary user), loopback of the
                # default output = SU (the far side of a call). The bar's
                # listener setting picks which channels actually capture.
                try:
                    from call import CallSession
                    channels = msg.get("channels") or ["mic", "sys"]
                    if not isinstance(channels, list) or not channels:
                        channels = ["mic", "sys"]
                    channels = [c for c in channels if c in ("mic", "sys")] or ["mic", "sys"]
                    call = CallSession(emit, language=language, model=model, channels=channels,
                                       transcriber=warm, record_dir=record_dir,
                                       note_audio_path=record_path)
                    call.start()
                except Exception as err:
                    call = None
                    emit({"type": "error", "kind": "call",
                          "message": f"Call mode could not start: {err}"})
                    continue
            else:
                recorder = None
                if record_path:
                    try:
                        recorder = WavRecorder(record_path)
                        emit({"type": "status", "message": f"recording -> {record_path}"})
                    except Exception as err:
                        log("recording open failed:", err)
                elif record_dir:
                    try:
                        recorder = WavRecorder(Path(record_dir) / "mic.wav")
                        emit({"type": "status", "message": f"recording mic -> {record_dir}"})
                    except Exception as err:
                        log("recording open failed:", err)
                dictation = Dictation(emit, language=language, model=model, transcriber=warm,
                                      recorder=recorder)
                dictation.ai_speaking = ai_speaking_state.get("on", False)
                try:
                    mic = MicStream(dictation.on_frame, emit)
                    mic.start()
                except Exception as err:
                    mic = None
                    dictation = None
                    emit({"type": "error", "kind": "no-mic", "message": str(err)})
                    continue
            emit({"type": "status", "message": f"listening ({language}, faster-whisper {model})"})

        elif mtype == "stop":
            stop_dictation(True)

        elif mtype == "state":
            on = bool(msg.get("ai_speaking"))
            ai_speaking_state["on"] = on
            if dictation is not None:
                dictation.ai_speaking = on
            if call is not None:
                call.set_ai_speaking(on)

        elif mtype == "shutdown":
            stop_dictation(False)
            return 0

    # stdin closed = host went away
    stop_dictation(False)
    return 0


ai_speaking_state = {"on": False}


# ---------------------------------------------------------------------------
# One-shot modes
# ---------------------------------------------------------------------------

def file_mode(path: str, language: str, model: str, chunked: bool) -> int:
    audio, sr = read_wav_mono(path)
    if sr != SAMPLE_RATE:
        audio = resample_linear(audio, sr, SAMPLE_RATE)
    t = Transcriber(model)
    t.load()
    audio = denoise(audio)

    t0 = time.perf_counter()
    text = fix_text(t.transcribe(audio, language), language)
    total_ms = (time.perf_counter() - t0) * 1000.0
    audio_ms = audio.size * 1000.0 / SAMPLE_RATE

    out = {
        "file": path,
        "language": language,
        "model": model,
        "text": text,
        "audio_ms": round(audio_ms, 1),
        "transcribe_ms": round(total_ms, 1),
        "rtf": round(total_ms / max(audio_ms, 1.0), 3),
    }

    if chunked:
        # Ultron-style streaming demo: feed the WAV at real-time pace through
        # the exact Dictation pipeline the app uses (VAD + overlapping live
        # chunks on the fast model, final on pause, background quality refine).
        events = []
        stream_t0 = time.perf_counter()

        def on_stream_ev(ev):
            events.append({"t_ms": round((time.perf_counter() - stream_t0) * 1000.0, 1), **ev})

        td = Transcriber(model)
        td.load()
        td.reset_auto()
        streamer = Dictation(on_stream_ev, language=language, model=model, transcriber=td)
        frame = 512
        for i in range(0, audio.size, frame):
            streamer.on_frame(audio[i:i + frame])
            time.sleep(frame / float(SAMPLE_RATE))
        feed_end_ms = round((time.perf_counter() - stream_t0) * 1000.0, 1)
        # Let the fast worker and the background quality refine finish.
        time.sleep(4.0)
        streamer.close()

        utts = {}
        for ev in events:
            if "utt" not in ev:
                continue
            u = utts.setdefault(ev["utt"], {
                "utt": ev["utt"], "chunks": [], "first_chunk_ms": None,
                "final_ms": None, "final": None, "refine_ms": None, "refine": None,
            })
            if ev["type"] == "chunk":
                if u["first_chunk_ms"] is None:
                    u["first_chunk_ms"] = ev["t_ms"]
                u["chunks"].append({"t_ms": ev["t_ms"], "ms": ev.get("ms"), "text": ev["text"]})
            elif ev["type"] == "final":
                u["final_ms"] = ev["t_ms"]
                u["final"] = ev["text"]
            elif ev["type"] == "refine":
                u["refine_ms"] = ev["t_ms"]
                u["refine"] = ev["text"]
        out["stream"] = {
            "auto_language": td.auto_lang,
            "live_model": td.live_model_name,
            "quality_model": td.model_name,
            "feed_end_ms": feed_end_ms,
            "utterance_count": len(utts),
            "utterances": list(utts.values()),
            "all_final_text": " ".join((u["final"] or "") for u in utts.values()).strip(),
        }
        live_ms = [c["ms"] for u in utts.values() for c in u["chunks"] if c.get("ms")]
        out["chunk_ms_avg"] = round(sum(live_ms) / len(live_ms), 1) if live_ms else None
        out["chunk_ms_max"] = round(max(live_ms), 1) if live_ms else None

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def check_runtime() -> int:
    import importlib

    missing = []
    for mod in ("numpy", "faster_whisper", "silero_vad", "sounddevice"):
        try:
            importlib.import_module(mod)
        except Exception as err:
            missing.append(f"{mod} ({err.__class__.__name__})")
    if missing:
        log("check-runtime: missing", ", ".join(missing))
        return 3
    log("check-runtime: ok")
    return 0


def self_test() -> int:
    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}{(' — ' + detail) if detail else ''}")
        if not ok:
            failures.append(name)

    print("self-test: imports")
    check("numpy", _try_import("numpy"))
    check("faster_whisper", _try_import("faster_whisper"))
    check("silero_vad", _try_import("silero_vad"))
    check("sounddevice", _try_import("sounddevice"))

    print("self-test: chunking (1.5 s / 0.5 s overlap)")
    ch = Chunker(SAMPLE_RATE)
    chunks = ch.feed(np.zeros(int(SAMPLE_RATE * 3.0), dtype=np.float32)) + ch.flush()
    # 3 s of audio, step 1.0 s → 2 full chunks + 1 s tail (> 0.5 s overlap)
    check("chunk count", len(chunks) == 3, f"got {len(chunks)}")
    check("chunk size", all(c[0].size == int(1.5 * SAMPLE_RATE) for c in chunks[:2]))
    check("overlap", chunks[0][1] + 1.0 == chunks[1][1] if len(chunks) > 1 else False)

    print("self-test: overlapping live chunks (Ultron-style)")
    from utils.streaming import ChunkStream, merge_overlap
    cs = ChunkStream(SAMPLE_RATE)
    cs.start_utterance()
    cs.push(np.ones(int(0.8 * SAMPLE_RATE), dtype=np.float32))
    c1 = cs.next_live_chunk()
    cs.push(np.ones(int(0.9 * SAMPLE_RATE), dtype=np.float32))
    c2 = cs.next_live_chunk()
    check("first live cut ~0.7 s", bool(c1 is not None and abs(c1.size - 0.8 * SAMPLE_RATE) < 1024))
    check("next live chunk is ~1.4 s with 0.5 s overlap", bool(c2 is not None and abs(c2.size - 1.4 * SAMPLE_RATE) < 1024), f"got {0 if c2 is None else c2.size}")
    check("overlap merges cleanly", merge_overlap("this is a test of live", "of live transcription") == "transcription")
    check("fuzzy overlap merges cleanly", merge_overlap("hello world", "world again") == "again")

    print("self-test: grammar fixes")
    check("tidy spacing", fix_text("क्या है  ?", "hi") == "क्या है?")
    check("roman map", fix_text("main nahi ja raha", "hi") == "मैं नहीं ja रहा")
    eng = "hello guys welcome back to my channel"
    check("English untouched in Hindi/Hinglish mode", fix_text(eng, "hi") == eng)
    check("English untouched in auto mode", fix_text("Hello, this is a test of the dictation system.", "auto") == "Hello, this is a test of the dictation system.")
    check("roman Hinglish converts in auto mode", fix_text("mujhe kal ek meeting hai", "auto") == "मुझे कल एक meeting है")
    check("prompt echo suppressed in auto mode", suppress_prompt_echo("यह हिंदी और English मिली-जुली बातचीत है।", "auto") == "")

    print("self-test: VAD on silence")
    try:
        vad = SileroVAD()
        evs = []
        for _ in range(10):
            evs += vad.push(np.zeros(VAD_FRAME, dtype=np.float32))
        check("silence = no speech", not evs, str(evs))
    except Exception as err:
        check("VAD loads", False, str(err))

    print("self-test: model load + silence transcription")
    try:
        t = Transcriber()
        t.load()
        raw = t.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32), "hi")
        cleaned = suppress_prompt_echo(raw, "hi")
        check("model loads; silence yields no text (prompt echo suppressed)",
              cleaned == "", f"raw={raw!r} cleaned={cleaned!r}")
    except Exception as err:
        check("model loads", False, str(err))

    print("self-test:", "ALL PASS" if not failures else f"{len(failures)} FAIL")
    return 0 if not failures else 1


def _try_import(mod: str) -> bool:
    try:
        __import__(mod)
        return True
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--stdio", action="store_true", help="run as the Electron sidecar")
    ap.add_argument("--file", metavar="WAV", help="transcribe a .wav file and exit")
    ap.add_argument("--language", default="hi", choices=["hi", "en", "auto"])
    ap.add_argument("--model", default=DEFAULT_MODEL, choices=MODELS)
    ap.add_argument("--chunked", action="store_true",
                    help="file mode: run the live chunk pipeline (VAD + tiny chunks + small refine) and report it")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--check-runtime", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        return self_test()
    if args.check_runtime:
        return check_runtime()
    if args.file:
        try:
            return file_mode(args.file, args.language, args.model, args.chunked)
        except Exception as err:
            # A bad WAV (e.g. float32 format the wave module rejects) must
            # answer cleanly, not with a traceback.
            print(json.dumps({"error": f"{type(err).__name__}: {err}", "file": args.file}))
            return 4
    return stdio_service(args.model)


if __name__ == "__main__":
    sys.exit(main())
