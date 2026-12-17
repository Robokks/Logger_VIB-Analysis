import sys, unittest, queue, threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"python"))
from acquisition_pipeline import Pipeline
from daq_input import DaqInput

class DirectInput(unittest.TestCase):
    config=("Dev1/ai0:15",102400,10240,10)
    @patch("nidaqmx.stream_readers.AnalogMultiChannelReader")
    @patch("nidaqmx.Task")
    def test_pipeline(self,task,reader):
        t=task.return_value
        t.channel_names=list(range(16))
        t.timing.samp_clk_rate=102400.
        o=SimpleNamespace(settings=dict(transport="NI-DAQmx",daq=self.config),
            guard=threading.Lock(),stop_flag=threading.Event(),online=Mock(),commands=queue.Queue(),
            capture=None,capture_status=("PREVIEW",),calibration=None)
        def read(buf,**kwargs):
            if read.i==2:
                o.stop_flag.set()
                raise RuntimeError("Stopped")
            buf[:]=np.arange(16)[:,None]+read.i
            read.i+=1
            return buf.shape[1]
        read.i=0
        reader.return_value.read_many_sample.side_effect=read
        p=Pipeline(o)
        with patch("socket.create_connection") as tcp:
            p.start()
            p.join()
            tcp.assert_not_called()
        self.assertIsNone(p.failure)
        o.online.emit.assert_called_once_with(16,102400,10240)
        first,second=p.analysis.get_nowait(),p.analysis.get_nowait()
        self.assertEqual(first.data.shape,(16,10240))
        self.assertEqual(first.data.dtype,np.float32)
        self.assertEqual(second.first,10240)
        self.assertEqual(first.data[15,0],15)
        self.assertEqual(second.data[15,0],16)
        t.close.assert_called_once()
    @patch("nidaqmx.Task")
    def test_release_on_error(self,task):
        task.return_value.start.side_effect=RuntimeError("device unavailable")
        task.return_value.channel_names=["ai0"]
        with self.assertRaisesRegex(RuntimeError,"device unavailable"):
            with DaqInput(self.config):pass
        task.return_value.close.assert_called_once()

if __name__=="__main__":unittest.main()
