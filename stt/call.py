"""Call mode: dual-channel live transcription.

PU (Primary User)  = the real microphone  — whoever sits at this machine.
SU (Secondary User) = WASAPI loopback of the default output device — whoever
is on the far side of a Zoom / Google Meet / WhatsApp call, captured
digitally from the system mixer (no acoustics, no echo problem: the two
channels never mix).

One shared whisper instance (CTranslate2 model ~500 MB in RAM once) serves
both channels through a single worker thread; each channel keeps its own
Silero VAD and utterance state machine. Events are channel-tagged:

  {"type":"partial","ch":"mic","text":...}   {"type":"final","ch":"sys",...}

Labeling PU/SU and per-user colours live in the Electron host (main.js);
the engine only reports which channel spoke.
"""
from __future__ import annotations

import queue
import threading
import time
from pathlib import Path

import numpy as np

from engine import (
    DEFAULT_MODEL, LANGUAGE_HINTS, MAX_UTTERANCE_S, MIN_PARTIAL_S,
    PARTIAL_EVERY_S, PREROLL_S, SAMPLE_RATE, VAD_FRAME, Transcriber, log,
)
from utils.grammar_fix import fix_text
from utils.preprocessing import SileroVAD, denoise, fit_vad_frames
from utils.recording import ChannelRecorderAdapter, MixWavRecorder, WavRecorder
from utils.streaming import ChunkStream, join_delta, merge_overlap

CALL_PARTIAL_EVERY_S = 0.35   # two channels share one CPU: slower partial cadence


class Channel:
    """One audio source's VAD + chunk-stream state machine (job-queue based).

    Mirrors engine.Dictation: overlapping live chunks go to the shared fast
    worker; the utterance end sends a fast final and queues a background
    quality refine. Each channel is fully independent (its own VAD, buffer,
    utterance id), so mic (PU) and speaker (SU) never mix.
    """

    def __init__(self, ch: str, jobs: queue.Queue, emit, language: str,
                 refine_jobs: "queue.Queue | None" = None) -> None:
        self.ch = ch
        self.jobs = jobs
        self.refine_jobs = refine_jobs
        self.emit = emit
        self.language = language
        self.recorder = None   # optional WavRecorder for this channel only
        self.vad = SileroVAD()
        self.speaking = False
        self.ai_speaking = False
        self._preroll = np.zeros(0, dtype=np.float32)
        self.stream = ChunkStream()
        self._state = None

    def emit_ch(self, ev: dict) -> None:
        ev["ch"] = self.ch
        self.emit(ev)

    def on_frame(self, frame: np.ndarray) -> None:
        if frame is None or frame.size == 0:
            return
        if self.recorder is not None:
            self.recorder.write(frame)
        for f in fit_vad_frames(frame):
            for ev in self.vad.push(f):
                if ev["type"] == "start":
                    self._on_start()
                elif ev["type"] == "end":
                    self._on_end()
            if self.speaking:
                self.stream.push(f)
                self._maybe_live()
                if self.stream.buf.size >= MAX_UTTERANCE_S * SAMPLE_RATE:
                    self._finish_utterance()
                    self.emit_ch({"type": "vad", "speech": False})
                    self.vad.reset()
            else:
                keep = int(PREROLL_S * SAMPLE_RATE)
                self._preroll = np.concatenate([self._preroll, f])[-keep:]

    def _on_start(self) -> None:
        self.speaking = True
        self.emit_ch({"type": "vad", "speech": True})
        utt = self.stream.start_utterance()
        self._state = {"utt": utt, "prev_text": ""}
        if self._preroll.size:
            self.stream.push(self._preroll)
        if self.ai_speaking and self.ch == "mic":
            # Only the local user can barge in on the AI; the far side of a
            # call is exactly what the AI is allowed to finish saying.
            self.emit({"type": "barge_in"})

    def _on_end(self) -> None:
        self.emit_ch({"type": "vad", "speech": False})
        self._finish_utterance()

    def _maybe_live(self) -> None:
        if self._state is None or self.jobs.qsize() >= 6:
            return
        audio = self.stream.next_live_chunk()
        if audio is None:
            return
        self.jobs.put(("live", self.ch, self._state, audio, self.language))

    def _finish_utterance(self) -> None:
        if not self.speaking:
            return
        self.speaking = False
        state = self._state
        self._state = None
        if state is None:
            return
        audio_ms = self.stream.buf.size * 1000.0 / SAMPLE_RATE
        rec = getattr(self, "recorder", None)
        if rec is not None:
            try:
                rec_end_ms = float(rec.frames) * 1000.0 / SAMPLE_RATE
                state["rec_end_ms"] = round(rec_end_ms, 1)
                state["rec_start_ms"] = round(max(0.0, rec_end_ms - audio_ms), 1)
            except Exception:
                pass
        self.stream.final_audio()
        full = self.stream.full_audio(max_s=MAX_UTTERANCE_S)
        if state["prev_text"] or audio_ms >= 400:
            self.jobs.put(("final", self.ch, state, full, audio_ms, self.language))
        if (self.refine_jobs is not None and full.size >= int(0.32 * SAMPLE_RATE)
                and self.refine_jobs.qsize() < 3):
            self.refine_jobs.put(("refine", self.ch, state, full, self.language))

class SpeakerLoopback:
    """Capture default OUTPUT mix (YouTube, any app) via WASAPI loopback.

    Place does not matter — we tap the speaker device, not a browser tab.
    Prefer sounddevice WASAPI loopback; fall back to soundcard.
    """

    def __init__(self, on_frame, emit=None) -> None:
        self.on_frame = on_frame
        self.emit = emit or (lambda _o: None)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="stt-call-sys", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        if self._run_soundcard() or self._run_wasapi():
            return
        self.emit({"type": "status", "message": "speaker loopback FAILED — enable stereo mix / default speaker"})
        self.on_frame(None)

    def _run_wasapi(self) -> bool:
        try:
            import queue as _q
            import sounddevice as sd
            wasapi = sd.WasapiSettings(loopback=True)
            out_dev = sd.default.device[1]
            q: _q.Queue = _q.Queue()

            def cb(indata, frames, time_info, status):
                if status:
                    log("loopback status:", status)
                q.put(indata[:, 0].copy())

            stream = sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="float32",
                blocksize=VAD_FRAME,
                device=out_dev,
                extra_settings=wasapi,
                callback=cb,
            )
            stream.start()
            self.emit({"type": "status", "message": "speaker loopback ON (WASAPI — any app audio)"})
            n = 0
            peak = 0.0
            while not self._stop.is_set():
                try:
                    frame = q.get(timeout=0.25)
                except _q.Empty:
                    continue
                arr = frame.astype(np.float32, copy=False)
                self.on_frame(arr)
                if arr.size:
                    peak = max(peak, float(np.sqrt(np.mean(np.square(arr)))))
                n += 1
                if n >= 32:
                    kind = "speaker audio" if peak > 0.008 else "speaker silence"
                    self.emit({"type": "status", "message": f"{kind} {peak:.3f} · loopback"})
                    n = 0
                    peak = 0.0
            stream.stop()
            stream.close()
            return True
        except Exception as err:
            log("WASAPI loopback failed:", err)
            self.emit({"type": "status", "message": f"WASAPI loopback failed: {err}"})
            return False

    def _run_soundcard(self) -> bool:
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass
        try:
            import soundcard as sc
            spk = sc.default_speaker()
            lb = sc.get_microphone(spk.id, include_loopback=True)
            self.emit({"type": "status", "message": f"speaker loopback ON (soundcard: {spk.name})"})
            with lb.recorder(samplerate=SAMPLE_RATE, channels=1) as rec:
                while not self._stop.is_set():
                    data = rec.record(numframes=VAD_FRAME)
                    if data.size:
                        self.on_frame(data.reshape(-1)[:VAD_FRAME].astype(np.float32))
            return True
        except Exception as err:
            log("soundcard loopback ended:", err)
            return False

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None


class CallSession:
    """Active channels + shared live/refine transcription workers.

    `channels` picks what to capture: ['mic'] (only PU), ['sys'] (only SU,
    the speaker loopback) or both — driven by the bar's listener setting.
    """

    def __init__(self, emit, language: str = "hi", model: str = DEFAULT_MODEL,
                 channels: list[str] | None = None, transcriber=None,
                 record_dir: str | None = None,
                 note_audio_path: str | None = None) -> None:
        self.emit = emit
        self.language = language
        self.jobs: queue.Queue = queue.Queue()
        self.refine_jobs: queue.Queue = queue.Queue()
        self.transcriber = transcriber or Transcriber(model)
        self.record_dir = record_dir
        self.note_audio_path = note_audio_path
        self._note_mix = None
        self.active = channels or ["mic", "sys"]
        self.mic_ch = Channel("mic", self.jobs, emit, language, self.refine_jobs)
        self.sys_ch = Channel("sys", self.jobs, emit, language, self.refine_jobs)
        self.mic_stream = None
        self.loopback = None
        self._worker = None
        self._refiner = None
        self._closed = False

    def start(self) -> None:
        from engine import MicStream

        self.transcriber.load()
        if self.note_audio_path:
            # One note-named WAV with whichever channels are active (both sides
            # mixed when listener=both). Saved beside the note, not in a temp dir.
            try:
                mix = MixWavRecorder(self.note_audio_path, channels=self.active)
                self._note_mix = mix
                if "mic" in self.active:
                    self.mic_ch.recorder = ChannelRecorderAdapter(mix, "mic")
                if "sys" in self.active:
                    self.sys_ch.recorder = ChannelRecorderAdapter(mix, "sys")
                self.emit({"type": "status",
                           "message": f"recording -> {self.note_audio_path}"})
            except Exception as err:
                log("note audio recording open failed:", err)
        if self.record_dir:
            # Separate files per channel: the two voices never share samples.
            try:
                if "mic" in self.active:
                    self.mic_ch.recorder = WavRecorder(Path(self.record_dir) / "mic.wav")
                if "sys" in self.active:
                    self.sys_ch.recorder = WavRecorder(Path(self.record_dir) / "speaker.wav")
                self.emit({"type": "status",
                           "message": f"recording -> {self.record_dir} (mic.wav / speaker.wav)"})
            except Exception as err:
                log("recording open failed:", err)
        if "mic" in self.active:
            self.mic_stream = MicStream(self.mic_ch.on_frame, self.emit)
            self.mic_stream.start()
        if "sys" in self.active:
            self.loopback = SpeakerLoopback(self.sys_ch.on_frame, self.emit)
            self.loopback.start()
        self._worker = threading.Thread(target=self._work, name="stt-call-worker", daemon=True)
        self._refiner = threading.Thread(target=self._refine_work, name="stt-call-refine", daemon=True)
        self._worker.start()
        self._refiner.start()
        sides = " + ".join({"mic": "PU", "sys": "SU"}.get(c, c) for c in self.active)
        self.emit({"type": "status", "message": f"call mode listening: {sides}"})

    def _apply_text(self, state: dict, raw: str, lang: str) -> str:
        text = suppress_echo_text(fix_text(raw, lang), lang)
        delta = merge_overlap(state["prev_text"], text)
        if delta:
            state["prev_text"] = join_delta(state["prev_text"], delta)
        return delta

    def _emit_live(self, ch: str, state: dict, delta: str) -> None:
        if delta:
            self.emit({
                "type": "chunk", "ch": ch, "utt": state["utt"], "text": delta,
                "ms": round(self.transcriber.last_ms, 1),
            })
        if state["prev_text"]:
            self.emit({
                "type": "partial", "ch": ch, "utt": state["utt"],
                "text": state["prev_text"],
                "ms": round(self.transcriber.last_ms, 1),
            })

    def _work(self) -> None:
        # Drains even after close() is called — a stop mid-utterance must
        # still deliver the queued finals.
        while True:
            job = self.jobs.get()
            if job is None:
                break
            try:
                kind = job[0]
                if kind == "live":
                    _, ch, state, audio, lang = job
                    raw = self.transcriber.transcribe(denoise(audio), lang, live=True)
                    self._emit_live(ch, state, self._apply_text(state, raw, lang))
                elif kind == "final":
                    _, ch, state, full, audio_ms, lang = job
                    text = state["prev_text"]
                    if full is not None and full.size >= int(0.2 * SAMPLE_RATE):
                        raw = self.transcriber.transcribe(denoise(full), lang, live=True)
                        clean = suppress_echo_text(fix_text(raw, lang), lang)
                        if clean:
                            text = clean
                            state["prev_text"] = clean
                    if text or audio_ms >= 400:
                        self.emit({
                            "type": "final", "ch": ch, "utt": state["utt"],
                            "text": text,
                            "ms": round(self.transcriber.last_ms, 1),
                            "audio_ms": round(audio_ms, 1),
                            "rec_start_ms": state.get("rec_start_ms"),
                            "rec_end_ms": state.get("rec_end_ms"),
                        })
            except Exception as err:
                # The worker serves BOTH channels — it must never die on one
                # bad job (a dead worker silently eats every final after it).
                log(f"call job failed ({job[1] if len(job) > 1 else '?'}):", err)

    def _refine_work(self) -> None:
        while True:
            job = self.refine_jobs.get()
            if job is None:
                break
            try:
                _, ch, state, audio, lang = job
                # Quality pass waits for a quiet moment so live chunks keep priority.
                while (not self._closed and
                       (self.mic_ch.speaking or self.sys_ch.speaking or not self.jobs.empty())):
                    time.sleep(0.12)
                if self._closed:
                    continue
                raw = self.transcriber.transcribe(denoise(audio), lang, live=False, beam=2)
                text = suppress_echo_text(fix_text(raw, lang), lang)
                final = state["prev_text"]
                if self._closed:
                    continue
                if text and final and text.strip() != final.strip():
                    state["prev_text"] = text
                    self.emit({
                        "type": "refine", "ch": ch, "utt": state["utt"],
                        "text": text, "ms": round(self.transcriber.last_ms, 1),
                        "rec_start_ms": state.get("rec_start_ms"),
                        "rec_end_ms": state.get("rec_end_ms"),
                    })
            except Exception as err:
                log(f"call refine failed:", err)

    def set_ai_speaking(self, on: bool) -> None:
        self.mic_ch.ai_speaking = on

    def stop(self) -> None:
        # Flush both channels so the last words are not lost.
        for ch in (self.mic_ch, self.sys_ch):
            if ch.speaking:
                ch._on_end()
        if self.mic_stream is not None:
            self.mic_stream.stop()
            self.mic_stream = None
        if self.loopback is not None:
            self.loopback.stop()
            self.loopback = None
        for ch in (self.mic_ch, self.sys_ch):
            if ch.recorder is not None and not isinstance(ch.recorder, ChannelRecorderAdapter):
                ch.recorder.close()
                ch.recorder = None
        if self._note_mix is not None:
            mix = self._note_mix
            self._note_mix = None
            mix.close()
            # The WAV is complete now; tell the host before the slow worker
            # drain so playback becomes available immediately after Stop.
            try:
                self.emit({"type": "recording_done", "path": str(mix.path)})
            except Exception:
                pass
        self._closed = True
        self.jobs.put(None)
        self.refine_jobs.put(None)
        if self._worker is not None:
            self._worker.join(timeout=60)   # drain: queued finals must land
            self._worker = None
        if self._refiner is not None:
            self._refiner.join(timeout=0.3)
            self._refiner = None

def suppress_echo_text(text: str, language: str) -> str:
    """Reuses engine's prompt-echo suppression (import-time function)."""
    from engine import suppress_prompt_echo
    return suppress_prompt_echo(text, language)
