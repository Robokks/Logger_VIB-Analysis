"""Real Qt windows, real simulator TCP, real Windows DLL; capture every workspace."""
import os,pathlib,sys,threading,time,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
from PySide6 import QtWidgets,QtTest,QtCore,QtGui
import numpy as np
from dashboard import Dashboard
from wave_tcp import Server
OUT=pathlib.Path("ui-screenshots")
def wait(pred,seconds=15):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        QtWidgets.QApplication.processEvents()
        if pred():return True
        # qWait can hold the GIL and starve Python recording workers.
        time.sleep(.05)
    QtWidgets.QApplication.processEvents()
    return bool(pred())
def capture(win,name):
    OUT.mkdir(exist_ok=True);end=time.monotonic()+.18
    while time.monotonic()<end:
        QtWidgets.QApplication.processEvents();time.sleep(.01)
    assert win.grab().save(str(OUT/(name+".png")))
class TestDashboardReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    def test_wait_releases_worker_thread(self):
        done=threading.Event()
        def worker():
            for _ in range(10):time.sleep(.02)
            done.set()
        t=threading.Thread(target=worker);t.start()
        try:self.assertTrue(wait(done.is_set,2),"Qt wait starved Python worker")
        finally:t.join(3)
    def test_startup_real_dashboard(self):
        win=Dashboard()
        try:
            win.show();QtTest.QTest.qWait(100)
            self.assertEqual(win.nav.count(),7)
            font=QtGui.QFontMetrics(win.font());self.assertTrue(all(font.inFont(ch) for ch in "Vibration DAS 0123456789"),"Missing text glyphs in Windows Qt font")
            print("Qt platform:",QtGui.QGuiApplication.platformName(),"font:",QtGui.QFontInfo(win.font()).family())
            self.assertIsNotNone(win.srs.plotItem.legend)
            self.assertTrue(win.cursor.isChecked())
            self.assertEqual(win.range_high.value(),10000);self.assertTrue(win.psd_cursor_enabled.isChecked())
            for i in range(7):
                win.nav.setCurrentIndex(i);self.assertEqual(win.pages.currentIndex(),i)
            self.assertTrue(win.empty_items[win.frf].isVisible())
        finally:win.close()
    def test_live_selection_theme_screenshots(self):
        server=Server(port=0,channels=20);thread=threading.Thread(target=server.serve,daemon=True);thread.start()
        win=Dashboard();win.resize(1500,940);win.show()
        try:
            self.assertTrue(server.ready.wait(10));win.port.setValue(server.port)
            win.connect_btn.click();self.assertTrue(wait(lambda:win.state.text()=="CONNECTED" and win.displayed is not None and win.displayed[1]["amplitude"] is not None),win.note.text())
            self.assertFalse(win.connect_btn.isEnabled());self.assertEqual(win.state.text(),"CONNECTED")
            self.assertEqual(win.selected(),[0,1,2,3]);self.assertIn("1,000.00 Hz",win.cursor_value.text())
            win.all_btn.click();self.assertEqual(len(win.selected()),20)
            self.assertEqual(len(win.extra_curves),19)
            win.search.setText("CH020");self.assertTrue(win.table.isRowHidden(0));self.assertFalse(win.table.isRowHidden(19));self.assertEqual(len(win.selected()),20);win.search.clear()
            win.none_btn.click();self.assertEqual(win.selected(),[]);self.assertEqual(len(win.extra_curves),0)
            for i in [0,3,5,8]:win.table.item(i,0).setCheckState(QtCore.Qt.CheckState.Checked)
            self.assertEqual(win.selected(),[0,3,5,8]);self.assertEqual(len(win.extra_curves),3)
            capture(win,"01-live-overlay-light")
            win.db.setChecked(True);win.logfreq.setChecked(True);win.range_high.setValue(5000);win.apply_range.click()
            self.assertTrue(win.spec.plotItem.ctrl.logXCheck.isChecked())
            np.testing.assert_allclose(win.spectrum_values(np.array([1.,10.])),[0,20])
            np.testing.assert_allclose(win.spectrum_values(np.array([1.,100.]),True),[0,20])
            win.db.setChecked(False);win.logfreq.setChecked(False);win.range_high.setValue(10000);win.apply_range.click()
            win.all_btn.click();win.layout_mode.setCurrentText("Grid")
            for n in (1,4,8,16):
                win.grid_size.setCurrentText(str(n));self.assertEqual(len(win.grid_plots),n);self.assertTrue(win.next_page.isEnabled())
            win.grid_size.setCurrentText("16");win.next_page.click();self.assertEqual(win.page_number,1);self.assertIn("CH017",win.grid_plots[0][0].plotItem.titleLabel.text)
            win.prev_page.click();win.grid_size.setCurrentText("4");capture(win,"02-time-grid-light")
            win.grid_domain.setCurrentText("FFT");capture(win,"03-fft-grid-light")
            win.theme.setCurrentText("Dark");capture(win,"04-fft-grid-dark")
            win.layout_mode.setCurrentText("Overlay");win.none_btn.click()
            for i in [0,3,5,8]:win.table.item(i,0).setCheckState(QtCore.Qt.CheckState.Checked)
            capture(win,"05-live-overlay-dark")
            win.theme.setCurrentText("Light");win.resize(960,650);QtTest.QTest.qWait(100)
            self.assertEqual(win.table.textElideMode(),QtCore.Qt.TextElideMode.ElideNone);self.assertGreaterEqual(win.table.columnWidth(0),142)
            self.assertLessEqual(win.width(),962,"Toolbar forces a wider minimum window")
            self.assertLessEqual(win.graph_toolbar.height(),46,"Toolbar should occupy a single compact row")
            self.assertEqual(win.table.horizontalScrollBar().maximum(),0,"All five channel columns must fit by default")
            self.assertGreaterEqual(win.channel_panel.width(),440)
            old_width=win.channel_panel.width();win.live_splitter.setSizes([320,600]);QtTest.QTest.qWait(100)
            self.assertGreater(win.channel_panel.width(),old_width,"Channel panel should resize via splitter")
            win.live_splitter.setSizes([490,440]);QtTest.QTest.qWait(100)
            capture(win,"06-small-window")
            # Reproduce stale row/column stretch with real plots at minimum size.
            win.all_btn.click();win.layout_mode.setCurrentText("Grid")
            for theme in ("Light","Dark"):
                win.theme.setCurrentText(theme)
                for before in ("4","8","16"):
                    win.grid_size.setCurrentText(before);QtTest.QTest.qWait(100)
                    win.grid_size.setCurrentText("1");QtTest.QTest.qWait(150)
                    self.assertEqual(len(win.grid_plots),1)
                    self.assertEqual(win.grid_layout.columnStretch(0),1)
                    self.assertEqual(win.grid_layout.rowStretch(0),1)
                    self.assertTrue(all(win.grid_layout.columnStretch(c)==0 for c in range(1,win.grid_layout.columnCount())))
                    self.assertTrue(all(win.grid_layout.rowStretch(r)==0 for r in range(1,win.grid_layout.rowCount())))
                    plot=win.grid_plots[0][0];area=win.grid_scroll.viewport()
                    self.assertGreaterEqual(plot.width(),area.width()-3,"Single plot must fill viewport width")
                    self.assertGreaterEqual(plot.height(),area.height()-3,"Single plot must fill viewport height")
                    self.assertEqual(win.grid_scroll.horizontalScrollBar().maximum(),0)
                capture(win,f"07-single-grid-{theme.lower()}-minimum")
            win.theme.setCurrentText("Light");win.layout_mode.setCurrentText("Overlay")
            win.resize(1500,940)
            for i,name in [(1,"random-empty"),(2,"sine-empty"),(3,"srs-empty"),(4,"acquisition"),(5,"channels"),(6,"diagnostics")]:
                win.nav.setCurrentIndex(i);capture(win,f"{10+i}-{name}-light")
                win.theme.setCurrentText("Dark");capture(win,f"{10+i}-{name}-dark");win.theme.setCurrentText("Light")
            win.disconnect_btn.click();self.assertTrue(wait(lambda:not win.worker.isRunning() and win.connect_btn.isEnabled(),8))
        finally:win.close();server.stop();thread.join(5)
if __name__=="__main__":unittest.main(verbosity=2)
