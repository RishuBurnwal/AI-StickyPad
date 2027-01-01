"""Session recording: 16 kHz mono 16-bit WAV writers.

Two modes:
  * WavRecorder — one raw channel (mic or loopback) to its own file.
  * MixWavRecorder — one note-named WAV combining whichever channels are
    active: with one channel it streams directly; with both it time-aligns
    mic (PU) + loopback (SU) frame buffers and writes their mono mix.
"""
from __future__ import annotations

import threading
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000


class WavRecorder:
    """Thread-safe streaming WAV writer (float32 frames in, 16-bit PCM out)."""

    def __init__(self, path, sample_rate: int = SAMPLE_RATE) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._wf = wave.open(str(self.path), "wb")
        self._wf.setnchannels(1)
        self._wf.setsampwidth(2)
        self._wf.setframerate(sample_rate)
        self._closed = False
        self.frames = 0

    def write(self, audio) -> None:
        if self._closed or audio is None:
            return
        try:
            a = np.asarray(audio, dtype=np.float32).reshape(-1)
            if a.size == 0:
                return
            a = np.nan_to_num(a, nan=0.0, posinf=1.0, neginf=-1.0)
            pcm = (np.clip(a, -1.0, 1.0) * 32767.0).astype("<i2")
            data = pcm.tobytes()
            with self._lock:
                if self._closed:
                    return
                self._wf.writeframes(data)
                self.frames += int(a.size)
        except Exception:
            # Never let a disk error kill the audio/transcription thread.
            self.close()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._wf.close()
            except Exception:
                pass


class MixWavRecorder:
    """Thread-safe mono mix of one or more channels into a single WAV file."""

    def __init__(self, path, sample_rate: int = SAMPLE_RATE) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._out = WavRecorder(self.path, sample_rate)
        self._channels: list[str] = []
        self._bufs: dict[str, np.ndarray] = {}
        self._closed = False

    def write(self, channel: str, audio) -> None:
        if self._closed or audio is None:
            return
        a = np.asarray(audio, dtype=np.float32).reshape(-1)
        if a.size == 0:
            return
        with self._lock:
            if self._closed:
                return
            if channel not in self._channels:
                self._channels.append(channel)
                self._bufs[channel] = np.zeros(0, dtype=np.float32)
            self._bufs[channel] = np.concatenate([self._bufs[channel], a])
            while True:
                if len(self._channels) == 1:
                    ch = self._channels[0]
                    buf = self._bufs[ch]
                    if buf.size == 0:
                        break
                    self._out.write(buf * 0.9)
                    self._bufs[ch] = np.zeros(0, dtype=np.float32)
                    break
                if not all(self._bufs[c].size for c in self._channels):
                    break
                n = min(self._bufs[c].size for c in self._channels)
                # Sum (clipped), not average: a silent mic must not halve the
                # far side's volume in the saved note audio.
                mix = sum(self._bufs[c][:n] for c in self._channels)
                self._out.write(np.clip(mix, -1.0, 1.0))
                for c in self._channels:
                    self._bufs[c] = self._bufs[c][n:]

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            # Flush whichever channel has leftover frames instead of losing the tail.
            if self._channels:
                longest = max(self._bufs.items(), key=lambda kv: kv[1].size, default=None)
                if longest and longest[1].size:
                    self._out.write(np.clip(longest[1] * 0.9, -1.0, 1.0))
            self._closed = True
            self._out.close()


class ChannelRecorderAdapter:
    """Binds one channel's write(frame) calls to a shared MixWavRecorder."""

    def __init__(self, mix: MixWavRecorder, channel: str) -> None:
        self.mix = mix
        self.channel = channel

    def write(self, audio) -> None:
        self.mix.write(self.channel, audio)

    def close(self) -> None:
        self.mix.close()
