import sys
import unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'python'))
from jki_sgl import SglFrames
from wave_tcp import Continuity


class TestJKI(unittest.TestCase):
    def test_variable_blocks(self):
        sizes = [10103, 10320, 10122, 20512, 100]
        source = np.arange(16*sum(sizes),dtype=np.float32).reshape(16,-1)
        buf = SglFrames(102400)
        continuity = Continuity()
        offset = 0
        outputs = []
        for n in sizes:
            buf.append(source[:,offset:offset+n].tolist())
            offset += n
            while (frame := buf.pop()) is not None:
                continuity.check(frame)
                self.assertEqual(frame.fs,102400)
                self.assertEqual(frame.data.shape,(16,10240))
                self.assertEqual(frame.data.dtype,np.float32)
                outputs.append(frame.data)
        np.testing.assert_array_equal(np.concatenate(outputs+[buf.pending],axis=1),source)

    def test_interleaved_ramps(self):
        for channels in (8,16,24,32):
            source=np.arange(channels,dtype="f")[:,None]+np.arange(2000,dtype="f")/2000
            buf=SglFrames(50000,block=500,channels=0,interleaved=True)
            for chunk in np.split(source,[719,1303],axis=1):
                buf.append(chunk.T.copy().reshape(channels,-1))
            np.testing.assert_array_equal(buf.pending,source)
            self.assertEqual(buf.pending.dtype,np.float32)

    def test_reject_invalid(self):
        buf = SglFrames(102400)
        for bad in ([[0]]*15, [[1]]*15+[[1,2]], [[np.nan]]*16, [[]]*16):
            with self.assertRaises(ValueError):
                buf.append(bad)
        self.assertEqual(buf.messages,0)


if __name__=='__main__':unittest.main()
