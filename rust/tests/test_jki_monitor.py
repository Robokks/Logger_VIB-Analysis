import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'python'))
from jki_monitor import Monitor
from jki_sgl import SglFrames
import numpy as np

class MonitorTest(unittest.TestCase):
    def test_gap_and_recovery(self):
        m=Monitor(32,102400)
        x=np.ones((32,10240),'f')
        for i in range(111):
            m.accept(x,i/10)
        r=m.snapshot(11.01)
        self.assertEqual(r['received_hz'],102400)
        self.assertEqual(r['repeated'],110)
        self.assertEqual(m.snapshot(11.5)['arrival_gaps'],1)
        m.reset_connection('timeout',127)
        m.accept(x,16)
        r=m.snapshot(16)
        self.assertEqual(r['discarded_per_channel'],127)
        self.assertEqual(r['arrival_gaps'],1)
        self.assertIsNone(r['received_hz'])
    def test_second_packets(self):
        m=Monitor(0,102400,True)
        buf=SglFrames(102400,channels=0,monitor=m)
        for i in range(18):
            buf.append(np.full((24,50000),i,dtype='f'),i)
            while buf.pop() is not None:pass
        self.assertEqual(buf.rate,50000)
        self.assertEqual(m.snapshot(17.9)['arrival_gaps'],0)
        self.assertEqual(m.snapshot(17.9)['received_hz'],50000)
        self.assertEqual(m.snapshot(19.1)['arrival_gaps'],1)
    def test_order(self):
        m=Monitor(32,102400)
        buf=SglFrames(102400,channels=32,monitor=m)
        x=np.arange(32*20480,dtype='f').reshape(32,-1)
        buf.append(x[:,:10111])
        buf.append(x[:,10111:])
        np.testing.assert_array_equal(np.concatenate([buf.pop().data,buf.pop().data],axis=1),x)
        self.assertEqual(m.total,20480)
        with self.assertRaises(ValueError):buf.append(x[:16])
    def test_low_to_high(self):
        buf=SglFrames(150,channels=0,monitor=Monitor(0,150,True))
        buf.append(np.ones((24,11)),0)
        for i in range(1,50):
            buf.append(np.ones((24,10200)),i/10)
            emitted=0
            while buf.pop() is not None:emitted+=1
            self.assertLessEqual(emitted,2)
        self.assertEqual(buf.rate,102000)
        self.assertEqual(buf.pending.shape[1],11)

    def test_dynamic(self):
        m=Monitor(0,102400,True)
        buf=SglFrames(102400,channels=0,monitor=m)
        now=0
        for channels,rate in [(32,102400),(8,102400),(8,50000),(16,50000),(32,51200),(32,102000)]:
            data=np.ones((channels,rate//10),dtype='f')
            for i in range(55):
                buf.append(data,now)
                now+=.1
                while buf.pop() is not None:pass
            self.assertEqual(buf.rate,rate)
            self.assertEqual(buf.channels,channels)
            self.assertEqual(buf.block,rate//10)
if __name__=='__main__':unittest.main()
