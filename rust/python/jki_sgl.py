"""JKI Cmd From RT carries separate SGL vectors without clock metadata."""
import time
from collections import deque
import numpy as np
from jki_waveform_transport import JkiWaveformTransport
from wave_tcp import Frame, NO_TRIGGER


def enable_numeric_decoder():
    """Batch the nwstreams 0.4.1 scalar unpack loop, preserving its list API."""
    import nwstreams.types as types
    import struct
    array = types.Array
    if not hasattr(array, "_unpack_flat") or hasattr(array, "_original_numeric_unpack"):
        return
    original = array._unpack_flat
    def unpack(self, buf, offset, count):
        if self.element in (types.SGL, types.DBL) and count>=128:
            code = self.element.fmt
            end = offset + count * self.element.size
            if end>len(buf):
                raise ValueError("Truncated JKI numeric vector")
            return list(struct.unpack_from(f"<{count}{code}",buf,offset)),end
        return original(self,buf,offset,count)
    array._original_numeric_unpack = original
    array._unpack_flat = unpack


class SglFrames:
    def __init__(self, rate, block=10240, channels=16, monitor=None, interleaved=False):
        self.interleaved = interleaved
        if not np.isfinite(rate) or rate <= 0 or not 1 <= block <= 65536:
            raise ValueError("Invalid JKI sample rate or frame size")
        self.dynamic = channels == 0
        self.auto_rate = bool(monitor and monitor.auto_rate)
        self.window = deque(maxlen=256)
        self.rate, self.block = rate, block
        self.channels, self.monitor = channels, monitor
        self.run = time.time_ns()
        self.seq = self.messages = self.last_size = 0
        self.pending = np.empty((channels, 0), np.float32)

    def new_segment(self, channels, rate):
        if self.monitor:
            self.monitor.change(channels, rate, self.pending.shape[1] if channels != self.channels else 0)
        if channels != self.channels:
            self.pending = np.empty((channels,0), np.float32)
        self.channels, self.rate = channels, rate
        self.block = min(65536,max(1,round(rate/10)))
        self.seq = 0
        self.run = time.time_ns()
        self.window.clear()

    def estimate(self, now, count):
        # Fit cumulative sample count against receiver time. Require two
        # consistent half windows so a burst or rate transition cannot set the FFT clock.
        w = self.window
        slow = bool(w and now-w[-1][0]>.3)
        if w and now-w[-1][0] > 1.65:
            w.clear()
        w.append((now,(w[-1][1] if w else 0)+count))
        while len(w)>2 and now-w[1][0]>(12 if slow else 4):
            w.popleft()
        if now-w[0][0]<3 or len(w)<(8 if slow else 10):
            return
        t, n = np.asarray(w).T
        t -= t[0]
        mid = len(t)//2
        def slope(a,b):
            a = a-a.mean()
            return np.dot(a,b-b.mean())/max(np.dot(a,a),1e-12)
        a,b = slope(t[:mid],n[:mid]),slope(t[mid:],n[mid:])
        # Median long-baseline slope suppresses jitter and edge samples from a prior rate.
        i,j = np.triu_indices(len(t),1)
        keep=t[j]-t[i]>=1.
        rate=float(np.median((n[j]-n[i])[keep]/(t[j]-t[i])[keep]))
        if slow:
            if abs(rate-self.rate)>.02*self.rate and abs(a-b)<.05*rate:
                self.new_segment(self.channels,max(1,round(rate,-1)))
            return
        if abs(rate-self.rate)<.05*self.rate and np.std(np.diff(t))>.01:
            return
        if rate>0 and abs(a-b)<.015*rate and abs(rate-self.rate)>.012*self.rate:
            self.new_segment(self.channels,max(1,round(rate,-1)))

    def append(self, arguments, now=None):
        if not 1 <= len(arguments) <= 160:
            raise ValueError("Expected 1 to 160 JKI channels")
        if not self.dynamic and len(arguments) != self.channels:
            raise ValueError(f"Expected {self.channels} JKI channels, received {len(arguments)}")
        x = np.asarray(arguments, dtype=np.float32)
        if x.ndim != 2 or not 1 <= x.shape[1] <= 65536 or not np.isfinite(x).all():
            raise ValueError("Expected finite, equal-length JKI SGL vectors")
        if self.interleaved:
            # LabVIEW sends one scan (all channels) at a time. Undo the
            # decoder's row grouping before joining variable-size messages.
            x = np.ascontiguousarray(x.reshape(-1, len(x)).T)
        if len(x) != self.channels:
            self.new_segment(len(x), self.rate)
        now = time.monotonic() if now is None else now
        if self.auto_rate:
            # A large increase in payload size must not fan out into hundreds
            # of tiny frames before the time-based estimator can catch up.
            if x.shape[1] > 8*self.block:
                self.new_segment(self.channels, self.rate)
                self.block = x.shape[1]
            self.estimate(now,x.shape[1])
        if self.monitor is not None:
            self.monitor.accept(x, now)
        self.pending = np.concatenate((self.pending, x), axis=1)
        self.messages += 1
        self.last_size = x.shape[1]

    def pop(self):
        if self.pending.shape[1] < self.block:
            return None
        data = self.pending[:, :self.block].copy()
        self.pending = self.pending[:, self.block:]
        frame = Frame(self.run, self.seq, self.seq*self.block, NO_TRIGGER, self.rate, 0, data)
        self.seq += 1
        return frame


class JkiSglTransport(JkiWaveformTransport):
    def __init__(self, host, local_name, remote_name, rate, nw=None, monitor=None, interleaved=True):
        if nw is None:
            enable_numeric_decoder()
        super().__init__(host, local_name, remote_name, idle_seconds=5, nw=nw)
        self.frames = SglFrames(rate, channels=monitor.expected if monitor else 16, monitor=monitor, interleaved=interleaved)

    def receive_frame(self):
        while True:
            frame = self.frames.pop()
            if frame is not None:
                return frame
            if time.monotonic() - self.last_message >= self.idle_seconds:
                raise OSError("No JKI Cmd From RT data for 5 seconds")
            try:
                msg = self.endpoint.receive(timeout=1)
            except TimeoutError:
                continue
            if msg.command == "Cmd From RT":
                try:
                    self.frames.append(msg.arguments)
                except (TypeError,ValueError) as exc:
                    if self.frames.monitor:
                        with self.frames.monitor.lock:
                            self.frames.monitor.invalid += 1
                    raise OSError(str(exc)) from exc
                self.last_message = time.monotonic()
