"""Chunk streaming helpers for live transcription (Ultron-style chunks).

An utterance is cut into overlapping windows (default: 1.1 s window, 0.6 s
step, first cut at 0.4 s) so the live model can transcribe each window while
the user is still speaking. Consecutive windows overlap, so `merge_overlap`
drops the words that belong to the previous window and only the new tail is
emitted. The final/pause pass re-decodes the whole utterance from the stream
buffer, so the live draft can be replaced by a clean sentence at commit time
(the same provisional-then-final behaviour OpenUltron uses).
"""
from __future__ import annotations

import os

import numpy as np

SAMPLE_RATE = 16000

# Tunables (env override for slow/fast machines)
LIVE_WINDOW_S = float(os.environ.get("STT_LIVE_WINDOW_S", "1.1"))
LIVE_STEP_S = float(os.environ.get("STT_LIVE_STEP_S", "0.6"))
FIRST_CUT_S = float(os.environ.get("STT_FIRST_CUT_S", "0.4"))
MIN_TAIL_S = 0.25
MAX_REFINE_S = float(os.environ.get("STT_REFINE_MAX_S", "15"))

_PUNCT = ".,!?;:।\"'()[]{}"


def _norm_words(text: str) -> list[str]:
    return [w.strip(_PUNCT).lower() for w in (text or "").split() if w.strip(_PUNCT)]


def merge_overlap(prev_text: str, new_text: str) -> str:
    """Drop words at the start of `new_text` that repeat the end of `prev_text`."""
    new_text = (new_text or "").strip()
    if not prev_text:
        return new_text
    raw_b = new_text.split()
    a = _norm_words(prev_text)
    b = _norm_words(new_text)
    if not raw_b or not a or not b:
        return new_text
    max_k = min(len(a), len(b), 12)
    for k in range(max_k, 0, -1):
        if a[-k:] == b[:k]:
            return " ".join(raw_b[k:]).strip()
    # Fuzzy fallback: tiny mishears word boundaries ("timeline" vs "time line",
    # "is a" vs "is it"). Compare the joined letters of the tail/head.
    pn = "".join(a)
    nn = "".join(b)
    for k in range(min(len(pn), len(nn), 24), 3, -1):
        if pn.endswith(nn[:k]):
            covered = 0
            acc = ""
            for w in raw_b:
                acc += "".join(_norm_words(w))
                covered += 1
                if len(acc) >= k:
                    break
            return " ".join(raw_b[covered:]).strip()
    return new_text


def join_delta(prev_text: str, delta: str) -> str:
    if prev_text and delta:
        return f"{prev_text} {delta}".strip()
    return prev_text or delta or ""


class ChunkStream:
    """Per-utterance audio buffer that yields overlapping live chunks."""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        self.sr = sample_rate
        self.window = int(LIVE_WINDOW_S * sample_rate)
        self.step = int(LIVE_STEP_S * sample_rate)
        self.first_cut = int(FIRST_CUT_S * sample_rate)
        self.reset_state()

    def reset_state(self) -> None:
        self.buf = np.zeros(0, dtype=np.float32)
        self.end = 0          # samples already included in the last live chunk
        self.emitted = False
        self.utt = 0

    def start_utterance(self) -> int:
        self.buf = np.zeros(0, dtype=np.float32)
        self.end = 0
        self.emitted = False
        self.utt += 1
        return self.utt

    def push(self, frame) -> None:
        if frame is not None and frame.size:
            self.buf = np.concatenate([self.buf, frame.astype(np.float32, copy=False)])

    def next_live_chunk(self):
        n = self.buf.size
        if not self.emitted:
            if n < self.first_cut:
                return None
        elif n - self.end < self.step:
            return None
        end = n
        # Cover everything since the last cut (minus a small overlap). If a
        # cut was skipped because the CPU was behind, this chunk is a bit
        # longer instead of losing words in the gap.
        overlap = max(0, self.window - self.step)
        start = 0 if not self.emitted else max(0, self.end - overlap)
        cap = int(3.0 * self.sr)
        if end - start > cap:
            start = end - cap
        self.end = end
        self.emitted = True
        return self.buf[start:end].copy()

    def final_audio(self):
        n = self.buf.size
        if n == 0:
            return None
        if not self.emitted:
            start = 0
        else:
            if n - self.end < int(MIN_TAIL_S * self.sr):
                return None
            start = max(0, self.end - (self.window - self.step))
        self.end = n
        self.emitted = True
        return self.buf[start:n].copy()

    def full_audio(self, max_s: float = MAX_REFINE_S):
        a = self.buf
        cap = int(max_s * self.sr)
        if a.size > cap:
            a = a[-cap:]
        return a.copy()
