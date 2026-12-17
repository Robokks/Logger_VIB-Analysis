"""Animated splash screen and fluid graph behaviour (kept zoom, calm Y axis, hover read-out)."""
import os,pathlib,sys,threading,time,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtCore,QtGui,QtTest,QtWidgets


class TestSplash(unittest.TestCase):
    def test_animates_and_hands_over(self):
        from splash import Splash
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        s=Splash();s.show();s.step("Loading analysis libraries",.3)
        first=s.grab().toImage();QtTest.QTest.qWait(250);s.step("Building workspace",.7);second=s.grab().toImage()
        self.assertNotEqual(first,second,"the splash must animate")
        self.assertGreater(s.progress,.05)
        self.assertEqual((s.width(),s.height()),(Splash.WIDTH,Splash.HEIGHT))
        window=QtWidgets.QWidget();started=time.monotonic()
        s.finish(window,minimum=.6)
        self.assertGreaterEqual(time.monotonic()-started,.2);self.assertFalse(s.isVisible());self.assertTrue(window.isVisible())
        window.close()

    def test_progress_never_runs_backwards(self):
        from splash import Splash
        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        s=Splash();s.step("a",.6);s.step("b",.2);self.assertAlmostEqual(s.target,.6);s.close()


class TestMotion(unittest.TestCase):
    def dashboard(self):
        from dashboard import Dashboard
        from wave_tcp import Server
        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        server=Server(port=0,channels=4,signal_mode="Broadband random");t=threading.Thread(target=server.serve,daemon=True);t.start()
        win=Dashboard();win.resize(1400,800);win.show()
        self.assertTrue(server.ready.wait(10));self.assertIsNone(server.error);win.port.setValue(server.port)
        win.connect_btn.click()
        end=time.monotonic()+20
        while time.monotonic()<end and not (win.state.text()=="CONNECTED" and win.displayed is not None):QtTest.QTest.qWait(50)
        self.assertEqual(win.state.text(),"CONNECTED",win.note.text())
        win.layout_mode.setCurrentText("Overlay");win.freeze.setChecked(True);QtTest.QTest.qWait(300)
        return win,server,t

    def test_user_zoom_is_kept_until_auto_scale(self):
        win,server,t=self.dashboard()
        try:
            f=win.displayed[0];full=len(getattr(win,"message_wave",None) if getattr(win,"message_wave",None) is not None else f.data[0])*1000/f.fs
            win.render_live();lo,hi=win.wave.viewRange()[0];self.assertAlmostEqual(lo,0,places=3);self.assertAlmostEqual(hi,full,places=2)
            win.wave.setXRange(5,10,padding=0);win.wave.getViewBox().sigRangeChangedManually.emit([True,True])
            for _ in range(3):win.render_live();QtTest.QTest.qWait(20)
            lo,hi=win.wave.viewRange()[0];self.assertAlmostEqual(lo,5,places=3);self.assertAlmostEqual(hi,10,places=3)
            self.assertTrue(win.motion.manual(win.wave))
            win.auto_scale();win.render_live();lo,hi=win.wave.viewRange()[0];self.assertAlmostEqual(lo,0,places=3);self.assertAlmostEqual(hi,full,places=2)
            self.assertFalse(win.motion.manual(win.wave))
            # a plain programmatic range change (live update) never counts as a user zoom
            win.render_live();self.assertFalse(win.motion.manual(win.wave))
        finally:win.close();server.stop();t.join(5)

    def test_y_axis_grows_at_once_and_relaxes_slowly(self):
        win,server,t=self.dashboard()
        try:
            f=win.displayed[0];c=max(win.channel.currentIndex(),0);n=f.data.shape[1]
            base=np.random.RandomState(1).randn(f.data.shape[0],n).astype(np.float32)
            win.message_wave=base*10;win.render_live();lo,hi=win.wave.viewRange()[1];self.assertGreater(hi,base[c].max()*10*.99)
            big=hi
            win.message_wave=base;win.render_live();lo2,hi2=win.wave.viewRange()[1]
            self.assertLess(hi2,big);self.assertGreater(hi2,base[c].max()*2,"must relax gradually, not snap to the small signal")
            for _ in range(40):win.render_live()
            hi3=win.wave.viewRange()[1][1];self.assertLess(hi3,base[c].max()*1.3);self.assertGreater(hi3,base[c].max())
            win.message_wave=base*30;win.render_live();self.assertGreater(win.wave.viewRange()[1][1],base[c].max()*30*.99)
            # the user's own Y zoom is left alone
            win.wave.setYRange(-1,1,padding=0);win.wave.getViewBox().sigRangeChangedManually.emit([True,True])
            win.render_live();self.assertEqual(tuple(round(v,6) for v in win.wave.viewRange()[1]),(-1.0,1.0))
        finally:win.close();server.stop();t.join(5)

    def test_zoom_is_released_by_domain_range_and_auto_button(self):
        win,server,t=self.dashboard()
        try:
            win.layout_mode.setCurrentText("Grid");win.grid_size.setCurrentText("4");win.grid_domain.setCurrentText("Time waveform");win.render_live()
            tile=win.grid_plots[0][0];f=win.displayed[0]
            tile.setXRange(5,10,padding=0);tile.getViewBox().sigRangeChangedManually.emit([True,True]);win.render_live()
            self.assertEqual(tuple(round(v,3) for v in tile.viewRange()[0]),(5.0,10.0))
            win.grid_domain.setCurrentText("FFT");win.render_live()
            lo,hi=win.limits(win.displayed[1]["frequency"]);got=tile.viewRange()[0]
            self.assertAlmostEqual(got[0],lo,places=3);self.assertAlmostEqual(got[1],hi,places=0,msg="a zoom made on the waveform must not stay on the FFT")
            # the frequency range controls win over an earlier mouse zoom
            win.layout_mode.setCurrentText("Overlay");win.render_live()
            win.spec.setXRange(100,200,padding=0);win.spec.getViewBox().sigRangeChangedManually.emit([True,True]);win.render_live()
            self.assertEqual(tuple(round(v) for v in win.spec.viewRange()[0]),(100,200))
            win.range_high.setValue(3000);win.range_low.setValue(0);win.range_changed()
            self.assertAlmostEqual(win.spec.viewRange()[0][1],3000,places=0)
            # the "A" button in the plot corner returns to the automatic view
            win.wave.setXRange(5,10,padding=0);win.wave.getViewBox().sigRangeChangedManually.emit([True,True]);self.assertTrue(win.motion.manual(win.wave))
            win.wave.plotItem.autoBtn.clicked.emit(win.wave.plotItem.autoBtn);self.assertFalse(win.motion.manual(win.wave))
        finally:win.close();server.stop();t.join(5)

    def test_ticking_a_channel_keeps_the_page(self):
        from PySide6 import QtCore
        win,server,t=self.dashboard()
        try:
            for i in range(3):win.table.item(i,0).setCheckState(QtCore.Qt.CheckState.Checked)
            win.layout_mode.setCurrentText("Grid");win.grid_size.setCurrentText("1");win.change_page(1);win.change_page(1);self.assertEqual(win.page_number,2)
            win.table.item(3,0).setCheckState(QtCore.Qt.CheckState.Checked);self.assertEqual(win.page_number,2,"ticking a channel must not jump back to page 1")
            win.table.item(0,0).setCheckState(QtCore.Qt.CheckState.Unchecked);self.assertEqual(win.page_number,2)
            win.grid_size.setCurrentText("4");self.assertEqual(win.page_number,0)
            self.assertTrue(win.rms_hint.isHidden(),"no permanent hint paragraph under the RMS selector")
        finally:win.close();server.stop();t.join(5)

    def test_hover_readout(self):
        win,server,t=self.dashboard()
        try:
            win.render_live();p=win.wave;QtTest.QTest.qWait(100)
            line,text=None,None
            point=QtCore.QPoint(p.viewport().width()//2,p.viewport().height()//2)
            win.motion.hover(p,point);line,text=win.motion.state[p]["hover"]
            self.assertTrue(text.isVisible());self.assertTrue(line.isVisible())
            self.assertRegex(text.toPlainText(),r"ms\n.*\S")
            # the same through the real event path (event filter on the viewport)
            win.motion.hide_hover(p);self.assertFalse(text.isVisible())
            event=QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove,QtCore.QPointF(point),p.viewport().mapToGlobal(QtCore.QPointF(point)),QtCore.Qt.MouseButton.NoButton,QtCore.Qt.MouseButton.NoButton,QtCore.Qt.KeyboardModifier.NoModifier)
            QtWidgets.QApplication.sendEvent(p.viewport(),event);self.assertTrue(text.isVisible())
            QtWidgets.QApplication.sendEvent(p.viewport(),QtCore.QEvent(QtCore.QEvent.Type.Leave));self.assertFalse(text.isVisible())
        finally:win.close();server.stop();t.join(5)


if __name__=="__main__":unittest.main()
