"""Continuous NI-DAQmx analog voltage input. One row per physical channel."""
import time
import numpy as np
from wave_tcp import Frame, NO_TRIGGER


def driver_error(exc):
    return RuntimeError(f"NI-DAQmx: {exc} Check NI MAX, NI Device Loader and NI Configuration Manager.")


def devices():
    try:
        from nidaqmx.system import System
        return [(d.name, d.product_type, d.is_simulated, len(d.ai_physical_chans))
                for d in System.local().devices if len(d.ai_physical_chans)]
    except Exception as exc:
        raise driver_error(exc) from exc


class DaqInput:
    def __init__(self, settings):
        self.settings = settings
        self.task = None
        self.seq = 0
        self.run = time.time_ns()

    def __enter__(self):
        try:
            import nidaqmx
            from nidaqmx.constants import AcquisitionType
            from nidaqmx.stream_readers import AnalogMultiChannelReader
            channels, rate, self.block, limit = self.settings
            if not channels or not 1 <= self.block <= 65536 or rate <= 0 or limit <= 0:
                raise ValueError("Check physical channels, rate, block size and voltage range")
            self.task = task = nidaqmx.Task()
            task.ai_channels.add_ai_voltage_chan(channels, min_val=-limit, max_val=limit)
            count = len(task.channel_names)
            if not 1 <= count <= 160:
                raise ValueError("Select 1 to 160 analog inputs")
            task.timing.cfg_samp_clk_timing(rate, sample_mode=AcquisitionType.CONTINUOUS,
                                            samps_per_chan=self.block * 10)
            self.reader = AnalogMultiChannelReader(task.in_stream)
            self.buffer = np.empty((count, self.block), dtype=np.float64)
            task.start()
            self.rate = float(task.timing.samp_clk_rate)
            self.timeout = max(2., 2*self.block/self.rate)
            return self
        except Exception as exc:
            self.close()
            raise driver_error(exc) from exc

    def receive_frame(self):
        n = self.reader.read_many_sample(self.buffer, number_of_samples_per_channel=self.block,
                                         timeout=self.timeout)
        if n != self.block:
            raise RuntimeError(f"NI-DAQmx short read: {n} of {self.block}")
        frame = Frame(self.run, self.seq, self.seq*self.block, NO_TRIGGER, self.rate, 0,
                      self.buffer.astype(np.float32))
        self.seq += 1
        return frame

    def shutdown(self, *_):
        # The acquisition thread owns the task and closes it after the bounded read.
        pass

    def close(self):
        task, self.task = self.task, None
        if task is not None:
            task.close()

    def __exit__(self, *exc):
        self.close()
