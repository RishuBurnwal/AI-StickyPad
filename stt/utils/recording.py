"""Session recording: 16 kHz mono 16-bit WAV writer, one per channel.

Mic (PU) and speaker loopback (SU) each get their own writer, so the two
voices are never mixed in the saved files. Capture stays on separate
channels (hardware separation), which is cleaner than any frequency filter.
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
