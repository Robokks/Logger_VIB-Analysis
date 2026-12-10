import pathlib,sys,socket,threading,unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
from wave_tcp import Server,receive
class SourceRate(unittest.TestCase):
    def test_selectable_rate(self):
        for rate in (25600,51200,102400,204800):
            s=Server(port=0,channels=2,limit=2,fs=rate);t=threading.Thread(target=s.serve,daemon=True);t.start()
            try:
                self.assertTrue(s.ready.wait(10))
                with socket.create_connection(("127.0.0.1",s.port),timeout=5) as c:
                    f=receive(c);self.assertEqual(f.fs,rate);self.assertEqual(f.data.shape,(2,round(rate*.05)))
            finally:s.stop();t.join(5)
if __name__=="__main__":unittest.main(verbosity=2)
