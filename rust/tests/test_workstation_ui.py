"""Exercise each new analysis workspace over actual loopback and native DLL."""
import os,pathlib,socket,sys,threading,time,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
from PySide6 import QtWidgets,QtTest,QtCore
import numpy as np
from dashboard import Dashboard
from wave_tcp import Server
class TestWorkstation(unittest.TestCase):
    def test_workspace_modes(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        for mode,key,page in [("Random / FRF","cross",1),("Swept sine","sine",2),("Transient / SRS","shock",3)]:
            with self.subTest(mode=mode):
                server=Server(port=0,channels=4);t=threading.Thread(target=server.serve,daemon=True);t.start()
                win=Dashboard();win.resize(1280,800);win.show()
                try:
                    self.assertTrue(server.ready.wait(10));self.assertIsNone(server.error)
                    win.saved_selection=[0];win.nav.setCurrentIndex(4);win.analysis.setCurrentText(mode);win.port.setValue(server.port)
                    win.config.item(0,4).setText("2");win.config.item(0,1).setText("Reference")
                    win.connect_btn.click();win.nav.setCurrentIndex(page)
                    deadline=time.monotonic()+15
                    while time.monotonic()<deadline:
                        QtTest.QTest.qWait(50)
                        if win.frame is None:continue
                        result=win.frame[1].get(key)
                        if result is not None and (key!="shock" or result[0].state==2):break
                    self.assertIsNotNone(win.frame,win.note.text())
                    result=win.frame[1].get(key);self.assertIsNotNone(result,win.note.text())
                    self.assertEqual(win.state.text(),"CONNECTED")
                    self.assertAlmostEqual(win.frame[1]["stats"]["rms"][0],2/np.sqrt(2),delta=.02)
                    if key=="cross":self.assertAlmostEqual(result["bins"][0,20]["coherence"],1.,places=6)
                    elif key=="sine":self.assertAlmostEqual(result[0].frequency_hz,1000.,delta=1);self.assertAlmostEqual(result[1][0]["fundamental_peak"],2.,delta=.03)
                    else:
                        self.assertEqual(result[0].state,2);self.assertTrue(np.isfinite(result[2]["residual_maximax"]).all());win.srs_component.setCurrentText("negative");QtTest.QTest.qWait(100);np.testing.assert_allclose(win.srs_line.yData,result[2]["negative"])
                    QtTest.QTest.qWait(100);out=pathlib.Path("ui-screenshots");out.mkdir(exist_ok=True)
                    self.assertTrue(win.grab().save(str(out/f"active-analysis-{page}-light.png")))
                    win.theme.setCurrentText("Dark");QtTest.QTest.qWait(150);self.assertTrue(win.grab().save(str(out/f"active-analysis-{page}-dark.png")));win.theme.setCurrentText("Light")
                    win.nav.setCurrentIndex(0);win.table.item(1,0).setCheckState(QtCore.Qt.CheckState.Checked);QtTest.QTest.qWait(100)
                    self.assertEqual(len(win.extra_curves[1][0].getData()[0]),5120)
                    win.freeze.setChecked(True);QtTest.QTest.qWait(100);old=win.displayed[0].seq;QtTest.QTest.qWait(200);self.assertEqual(win.displayed[0].seq,old)
                    win.freeze.setChecked(False)
                    deadline=time.monotonic()+5
                    while win.displayed[0].seq<=old and time.monotonic()<deadline:QtTest.QTest.qWait(50)
                    self.assertGreater(win.displayed[0].seq,old)
                    win.nav.setCurrentIndex(6);self.assertGreaterEqual(win.event_table.rowCount(),1)
                finally:win.close();server.stop();t.join(5)
if __name__=="__main__":unittest.main(verbosity=2)
