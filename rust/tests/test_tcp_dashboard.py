"""Windows tests: actual simulator TCP server, actual DLL, Qt widgets and plots."""
import os,pathlib,socket,sys,threading,time,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtWidgets,QtTest,QtCore
from wave_tcp import Server,receive,Continuity,Frame,encode,FS,NO_TRIGGER
from vibration import MultiEngine,load_dll
from dashboard import Dashboard
class TestTCP(unittest.TestCase):
    def test_stream_128_160(self):
        for c in (128,160):
            server=Server(port=0,channels=c,limit=4);t=threading.Thread(target=server.serve,daemon=True);t.start()
            try:
                self.assertTrue(server.ready.wait(10));self.assertIsNone(server.error)
                continuity=Continuity()
                with socket.create_connection(("127.0.0.1",server.port),timeout=5) as s, MultiEngine(load_dll(),c,FS,2048) as e:
                    for i in range(4):
                        f=receive(s);continuity.check(f);self.assertEqual(f.first,i*5120);self.assertEqual(f.data.shape,(c,5120))
                        self.assertTrue(e.submit(f.first,f.data));r=e.wait(i+1)
                        np.testing.assert_array_equal(r["amplitude"].argmax(axis=1),np.arange(c)%20+20)
                        np.testing.assert_allclose(r["amplitude"][np.arange(c),np.arange(c)%20+20],1+np.arange(c)*.01,rtol=1e-5)
                self.assertEqual(server.sent,4)
            finally:server.stop();t.join(5)
            self.assertFalse(t.is_alive())
    def test_crc_and_continuity(self):
        a,b=socket.socketpair()
        try:
            f=Frame(1,0,0,NO_TRIGGER,FS,0,np.zeros((2,4),np.float32))
            h,p=encode(f);a.sendall(h);a.sendall(bytes(p)[:-1]+b"X")
            with self.assertRaisesRegex(ValueError,"CRC"):receive(b)
        finally:a.close();b.close()
        c=Continuity();c.check(f)
        with self.assertRaisesRegex(ValueError,"discontinuity"):c.check(Frame(1,2,8,NO_TRIGGER,FS,0,f.data))
    def test_gui_connect_plot_disconnect(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        server=Server(port=0,channels=8);t=threading.Thread(target=server.serve,daemon=True);t.start()
        win=Dashboard();win.show()
        try:
            self.assertTrue(server.ready.wait(10));self.assertIsNone(server.error)
            win.port.setValue(server.port);win.connect_btn.click()
            deadline=time.monotonic()+15
            while time.monotonic()<deadline and (win.frame is None or win.frame[1]["amplitude"] is None):QtTest.QTest.qWait(50)
            self.assertIsNotNone(win.frame,win.note.text());self.assertIsNotNone(win.frame[1]["amplitude"])
            QtTest.QTest.qWait(200);self.assertEqual(win.table.rowCount(),8);self.assertEqual(win.state.text(),"CONNECTED")
            win.table.item(3,0).setCheckState(QtCore.Qt.CheckState.Checked);win.channel.setCurrentIndex(3);QtTest.QTest.qWait(200)
            self.assertEqual(len(win.wave_line.getData()[0]),5120);self.assertEqual(len(win.spec_line.getData()[0]),1025)
            self.assertEqual(win.spec_line.getData()[1].argmax(),23)
            self.assertTrue(win.grab().save("dashboard-ci.png"))
            win.disconnect_btn.click()
            deadline=time.monotonic()+8
            while time.monotonic()<deadline and win.worker.isRunning():QtTest.QTest.qWait(50)
            self.assertFalse(win.worker.isRunning());QtTest.QTest.qWait(100)
            self.assertTrue(win.connect_btn.isEnabled())
            win.connect_btn.click()
            deadline=time.monotonic()+10
            while time.monotonic()<deadline and win.frame is None:QtTest.QTest.qWait(50)
            self.assertIsNotNone(win.frame,win.note.text())
        finally:win.close();server.stop();t.join(5)
if __name__=="__main__":unittest.main(verbosity=2)
