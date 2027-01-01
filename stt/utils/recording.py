"""Session recording: 16 kHz mono 16-bit WAV writers.

Two modes:
  * WavRecorder — one raw channel (mic or loopback) to its own file. If the
    file already exists it is appended to, so separate recording sessions on
    the same note keep adding chunks to one continuous recording.
  * MixWavRecorder — one note-named WAV combining whichever channels are
    active: with one channel it streams directly; with both it time-aligns
    mic (PU) + loopback (SU) frame buffers and writes their mono mix.
"""
from __future__ import annotations

import struct
import threading
import time
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
HEADER_BYTES = 44


def _wav_header(sample_rate: int, data_bytes: int) -> bytes:
    byte_rate = sample_rate * 2          # mono, 16-bit
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + data_bytes, b"WAVE",
        b"fmt ", 16, 1, 1, sample_rate, byte_rate, 2, 16,
        b"data", data_bytes,
    )


def _existing_data_bytes(path: Path, sample_rate: int) -> int | None:
    """Length of PCM payload in an existing compatible WAV, else None."""
    try:
        size = path.stat().st_size
        if size < HEADER_BYTES:
            return None
        with open(path, "rb") as fh:
            head = fh.read(HEADER_BYTES)
        (riff, _riff_size, wave_id, fmt_id, fmt_size, fmt, channels, rate,
         _byte_rate, align, bits, data_id, _data_size) = struct.unpack(
            "<4sI4s4sIHHIIHH4sI", head)
        if (riff != b"RIFF" or wave_id != b"WAVE" or fmt_id != b"fmt "
                or data_id != b"data" or fmt != 1 or channels != 1
                or bits != 16 or align != 2 or rate != sample_rate
                or fmt_size != 16):
            return None
        # Use the actual file length rather than the header size: a previous
        # run killed mid-recording may have left a zero/stale header length,
        # and its tail is still valid PCM that we want to keep.
        return max(0, size - HEADER_BYTES)
    except Exception:
        return None


class WavRecorder:
    """Thread-safe streaming WAV writer (float32 frames in, 16-bit PCM out).

    Opens an existing compatible WAV in append mode and continuously keeps
    its header length fields up to date, so the recording is playable even
    while another session is appending to it.
    """

    def __init__(self, path, sample_rate: int = SAMPLE_RATE) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._sample_rate = sample_rate
        self._lock = threading.Lock()
        self._closed = False
        existing = _existing_data_bytes(self.path, sample_rate) if self.path.exists() else None
        if existing is not None and self.path.exists():
            self._data_bytes = existing
            self._fh = open(self.path, "r+b")
            self._fh.seek(HEADER_BYTES + self._data_bytes)
        else:
            self._data_bytes = 0
            self._fh = open(self.path, "w+b")
            self._fh.write(_wav_header(sample_rate, 0))
            self._fh.flush()
        self.frames = self._data_bytes // 2
        self._write_header_locked()

    def _write_header_locked(self) -> None:
        self._fh.seek(0)
        self._fh.write(_wav_header(self._sample_rate, self._data_bytes))
        self._fh.seek(HEADER_BYTES + self._data_bytes)
        self._fh.flush()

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
                self._fh.seek(HEADER_BYTES + self._data_bytes)
                self._fh.write(data)
                self._data_bytes += len(data)
                self.frames += int(a.size)
                self._write_header_locked()
        except Exception:
            # Never let a disk error kill the audio/transcription thread.
            self.close()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._write_header_locked()
                self._fh.close()
            except Exception:
                pass


MIX_WAIT_S = 1.5


class MixWavRecorder:
    """Thread-safe mono mix of one or more channels into a single WAV file."""

    def __init__(self, path, sample_rate: int = SAMPLE_RATE, channels=None) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._out = WavRecorder(self.path, sample_rate)
        self._channels: list[str] = []
        self._bufs: dict[str, np.ndarray] = {}
        self._expected = [c for c in (channels or []) if c]
        self._first_at: float | None = None
        self._closed = False

    @property
    def frames(self) -> int:
        """Frames written to the mixed WAV so far (includes appended audio)."""
        return self._out.frames

    def _drain_locked(self, final: bool = False) -> None:
        while self._channels:
            if len(self._channels) == 1:
                ch = self._channels[0]
                buf = self._bufs[ch]
                if not buf.size:
                    return
                self._out.write(buf * 0.9)
                self._bufs[ch] = np.zeros(0, dtype=np.float32)
                return
            if all(self._bufs[c].size for c in self._channels):
                n = min(self._bufs[c].size for c in self._channels)
                # Sum (clipped), not average: a silent mic must not halve the
                # far side's volume in the saved note audio.
                mix = sum(self._bufs[c][:n] for c in self._channels)
                self._out.write(np.clip(mix, -1.0, 1.0))
                for c in self._channels:
                    self._bufs[c] = self._bufs[c][n:]
                continue
            if not final:
                return
            avail = [c for c in self._channels if self._bufs[c].size]
            if not avail:
                return
            if len(avail) == 1:
                c = avail[0]
                self._out.write(np.clip(self._bufs[c] * 0.9, -1.0, 1.0))
                self._bufs[c] = np.zeros(0, dtype=np.float32)
                return
            n = min(self._bufs[c].size for c in avail)
            mix = sum(self._bufs[c][:n] for c in avail)
            self._out.write(np.clip(mix, -1.0, 1.0))
            for c in avail:
                self._bufs[c] = self._bufs[c][n:]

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
            if self._first_at is None:
                self._first_at = time.monotonic()
            if self._expected and any(c not in self._channels for c in self._expected):
                # Hold the start briefly so mic + speaker mix from sample 0.
                # If the other side never starts (failed loopback), stream the
                # active channel anyway instead of buffering forever.
                if time.monotonic() - self._first_at < MIX_WAIT_S:
                    return
                self._expected = []
            self._drain_locked(False)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            # Flush everything still buffered so no channel is lost (e.g. a
            # failed loopback or the last tail of a single-sided session).
            self._drain_locked(True)
            self._closed = True
            self._out.close()


class ChannelRecorderAdapter:
    """Binds one channel's write(frame) calls to a shared MixWavRecorder."""

    def __init__(self, mix: MixWavRecorder, channel: str) -> None:
        self.mix = mix
        self.channel = channel

    def write(self, audio) -> None:
        self.mix.write(self.channel, audio)

    @property
    def frames(self) -> int:
        return self.mix.frames

    def close(self) -> None:
        self.mix.close()
