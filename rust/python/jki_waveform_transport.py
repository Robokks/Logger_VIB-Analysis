"""Convert JKI Network Stream waveform messages into dashboard Frames."""
import time

import numpy as np

from wave_tcp import Frame, NO_TRIGGER


class WaveformFrames:
    def __init__(self, run=None):
        self.run = int(run if run is not None else time.time_ns()) & ((1 << 64) - 1)
        self.sequence = 0
        self.dt = None
        self.samples = None
        self.channels = None

    def convert(self, message):
        waves = tuple(message.arguments)
        if not 1 <= len(waves) <= 160:
            raise ValueError(f"Expected 1-160 waveforms, received {len(waves)}")
        try:
            dt = float(waves[0].dt)
            t0 = float(waves[0].t0)
            samples = len(waves[0].y)
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("JKI message arguments are not LabVIEW waveforms") from exc
        if not np.isfinite(dt) or dt <= 0 or not np.isfinite(t0) or not 1 <= samples <= 65536:
            raise ValueError("Invalid waveform timing or sample count")
        if self.dt is None:
            self.dt, self.samples, self.channels = dt, samples, len(waves)
        elif (dt != self.dt or samples != self.samples or len(waves) != self.channels):
            raise ValueError("Waveform configuration changed; reconnect to start a new run")
        tolerance = max(abs(dt) * 1e-6, 1e-12)
        for wave in waves:
            if (len(wave.y) != samples or abs(float(wave.dt) - dt) > tolerance
                    or abs(float(wave.t0) - t0) > tolerance):
                raise ValueError("Waveform channels are not synchronized")
        # JKI supplies no source sequence counter.  Treat successfully received blocks
        # as contiguous; t0 may be a send-time value and therefore follows the jittery
        # PC/RT loop rather than the waveform sample clock.
        first = self.sequence * samples
        data = np.asarray([wave.y for wave in waves], dtype=np.float32)
        if data.shape != (len(waves), samples) or not np.isfinite(data).all():
            raise ValueError("Invalid waveform sample array")
        frame = Frame(self.run, self.sequence, first, NO_TRIGGER, 1.0 / dt, 0,
                      np.ascontiguousarray(data))
        self.sequence += 1
        return frame


class JkiWaveformTransport:
    def __init__(self, host, local_name="PC", remote_name="RT", idle_seconds=30.0,
                 nw=None):
        if nw is None:
            try:
                import nwstreams as nw
            except ImportError as exc:
                raise RuntimeError("Install nwstreams 0.4.1 for JKI waveform input") from exc
        self.nw = nw
        self.endpoint = nw.JKIEndpoint(host, my_name=local_name, remote_name=remote_name,
                                       retry_for=3, timeout=3)
        self.frames = WaveformFrames()
        self.idle_seconds = float(idle_seconds)
        self.last_message = time.monotonic()
        self.entered = False

    def __enter__(self):
        self.endpoint.__enter__()
        self.entered = True
        self.last_message = time.monotonic()
        return self

    def receive_frame(self):
        while True:
            try:
                message = self.endpoint.receive(timeout=min(2.0, self.idle_seconds))
            except TimeoutError:
                if time.monotonic() - self.last_message >= self.idle_seconds:
                    raise OSError(f"No JKI waveform for {self.idle_seconds:g} seconds")
                continue
            self.last_message = time.monotonic()
            return self.frames.convert(message)

    def close(self):
        self.endpoint.close()

    def shutdown(self, *_):
        self.close()

    def __exit__(self, *exc):
        self.close()

