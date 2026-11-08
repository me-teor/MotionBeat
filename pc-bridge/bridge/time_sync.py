"""Four-timestamp offset estimation and modular clock/sequence utilities."""

from collections import deque
from dataclasses import dataclass
import math
import time

MOD32 = 1 << 32


def unwrap32(value: int, reference: int) -> int:
    if type(value) is not int or not 0 <= value < MOD32:
        raise ValueError("tick must be uint32")
    delta = (value - reference) % MOD32
    if delta == MOD32 // 2:
        raise ValueError("ambiguous half-range clock jump")
    if delta > MOD32 // 2:
        delta -= MOD32
    return reference + delta


@dataclass(frozen=True, slots=True)
class ClockEstimate:
    offset_ms: float
    rtt_ms: float
    device_reference: int
    measured_pc_ms: float


class TimeSynchronizer:
    def __init__(self, *, max_rtt_ms=100.0, max_age_ms=30000.0, window=5):
        self.max_rtt_ms = max_rtt_ms
        self.max_age_ms = max_age_ms
        self._samples = deque(maxlen=window)
        self.estimate: ClockEstimate | None = None

    def add_exchange(self, t1: float, t2: int, t3: int, t4: float) -> ClockEstimate:
        if not all(math.isfinite(v) for v in (t1, t4)) or t4 < t1:
            raise ValueError("invalid PC timestamp order")
        reference = self.estimate.device_reference if self.estimate else t2
        d2 = unwrap32(t2, reference)
        d3 = unwrap32(t3, d2)
        if d3 < d2:
            raise ValueError("device response precedes receipt")
        rtt = (t4 - t1) - (d3 - d2)
        if rtt < 0 or rtt > self.max_rtt_ms:
            raise ValueError("clock sample RTT is outside the acceptance range")
        sample = ClockEstimate(((d2 - t1) + (d3 - t4)) / 2, rtt, d3, t4)
        self._samples.append(sample)
        self.estimate = min(self._samples, key=lambda s: s.rtt_ms)
        return sample

    def start_burst(self):
        # Keep the previous reference for rollover, but choose only fresh samples.
        self._samples.clear()

    def valid(self, now_ms=None):
        now = time.monotonic() * 1000 if now_ms is None else now_ms
        return (self.estimate is not None and 0 <= now - self.estimate.measured_pc_ms <= self.max_age_ms)

    def to_pc(self, tick_ms: int) -> tuple[int, float]:
        if self.estimate is None:
            raise ValueError("clock has not been synchronized")
        device_ms = unwrap32(tick_ms, self.estimate.device_reference)
        return device_ms, device_ms - self.estimate.offset_ms

    def public(self):
        s = self.estimate
        return {"quality": "GOOD" if self.valid() else "DEGRADED",
                "rtt_ms": s.rtt_ms if s else 0,
                "offset_ms": s.offset_ms if s else 0,
                "measured_pc_ms": s.measured_pc_ms if s else 0}


class SequenceWindow:
    """Track the complete notification stream, including control messages."""

    def __init__(self):
        self.last = None
        self.bits = 0
        self.missing = 0
        self.duplicates = 0
        self.reordered = 0

    def observe(self, seq: int) -> str:
        if type(seq) is not int or not 0 <= seq <= 65535:
            raise ValueError("seq must be uint16")
        if self.last is None:
            self.last, self.bits = seq, 1
            return "new"
        delta = (seq - self.last) & 0xFFFF
        if delta == 0:
            self.duplicates += 1
            return "duplicate"
        if delta < 32768:
            self.missing += delta - 1
            self.bits = ((self.bits << min(delta, 64)) | 1) & ((1 << 64) - 1)
            self.last = seq
            return "gap" if delta > 1 else "new"
        behind = 65536 - delta
        if behind >= 64:
            self.reordered += 1
            return "old"
        bit = 1 << behind
        if self.bits & bit:
            self.duplicates += 1
            return "duplicate"
        self.bits |= bit
        self.reordered += 1
        return "reordered"
