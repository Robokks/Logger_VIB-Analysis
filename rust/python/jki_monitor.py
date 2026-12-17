"""Receiver-side diagnostics. JKI arrays have no source sample index."""
from collections import deque
from threading import Lock
import time
import numpy as np


class Monitor:
    def __init__(self, channels, nominal, auto_rate=False):
        self.expected = channels
        self.auto_rate = auto_rate
        self.changes = 0
        self.channels, self.nominal = channels, nominal
        self.lock = Lock()
        self.history = deque(maxlen=4096)
        self.last = self.previous = None
        self.total = self.messages = self.invalid = self.repeats = self.gaps = 0
        self.discarded = self.last_size = 0
        self.intervals = deque(maxlen=7)
        self.threshold = 1.65
        self.longest = 0.
        self.error = ""
        self.flat = ()

    def change(self, channels, rate, remainder):
        with self.lock:
            self.changes += int(bool(self.channels))
            self.channels, self.nominal = channels, rate
            self.discarded += remainder
            self.history.clear()
            self.total = 0
            self.previous = None

    def reset_connection(self, reason, buffered):
        with self.lock:
            self.error = reason
            self.discarded += buffered
            self.history.clear()
            self.previous = None

    def accept(self, x, now):
        with self.lock:
            if self.last is not None:
                interval = now-self.last
                self.longest = max(self.longest,interval)
                if 0 < interval < 1.4:
                    self.intervals.append(interval)
                    if len(self.intervals)>=3:
                        self.threshold=max(.25,1.65*float(np.median(self.intervals)))
                if interval > self.threshold:
                    self.gaps += 1
                    self.history.clear()
            self.error = ""
            self.last = now
            self.last_size = x.shape[1]
            self.messages += 1
            self.total += self.last_size
            self.repeats += int(self.previous is not None and np.array_equal(x,self.previous))
            self.previous = x
            self.flat = tuple((np.flatnonzero(x.max(1)==x.min(1))+1).tolist())
            self.history.append((now,self.total))
            while len(self.history)>2 and self.history[1][0]<=now-10:
                self.history.popleft()

    def snapshot(self, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            age = None if self.last is None else now-self.last
            stale = age is not None and age>self.threshold
            rate = None
            if not stale and self.history:
                elapsed = self.last-self.history[0][0]
                if elapsed>=1:
                    rate = (self.total-self.history[0][1])/elapsed
            state = 'RETRYING' if self.error else 'WAITING' if age is None else 'STALE' if stale else 'LIVE'
            return dict(state=state,channels=self.channels,configured_hz=self.nominal,received_hz=round(rate,2) if rate else None,
                        messages=self.messages,samples_per_channel=self.total,last_block=self.last_size,
                        age_ms=round(age*1000) if age is not None else None,gap_threshold_ms=round(self.threshold*1000),arrival_gaps=self.gaps+int(stale),
                        max_gap_ms=round(max(self.longest,age or 0)*1000),invalid=self.invalid,
                        repeated=self.repeats,discarded_per_channel=self.discarded,
                        flat_channels=' '.join(map(str,self.flat)),error=self.error)
