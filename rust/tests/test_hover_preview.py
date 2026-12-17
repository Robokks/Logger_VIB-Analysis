"""Hover preview: resting the pointer on a graph pops up that channel's waveform and FFT; leaving closes it."""
import os,pathlib,sys,tempfile,threading,time,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtCore,QtGui,QtTest,QtWidgets
from acceleration_units import G0


def move(plot,x=None,y=None):
    view=plot.viewport();local=QtCore.QPointF(x if x is not None else view.width()//2,y if y is not None else view.height()//2)
    event=QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove,local,view.mapToGlobal(local),QtCore.Qt.MouseButton.NoButton,QtCore.Qt.MouseButton.NoButton,QtCore.Qt.KeyboardModifier.NoModifier)
    QtWidgets.QApplication.sendEvent(view,event)


def leave(plot):QtWidgets.QApplication.sendEvent(plot.viewport(),QtCore.QEvent(QtCore.QEvent.Type.Leave))


class TestHoverPreview(unittest.TestCase):
    def dashboard(self):
        from dashboard import Dashboard
        from wave_tcp import Server
        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        server=Server(port=0,channels=4,signal_mode="Broadband random");t=threading.Thread(target=server.serve,daemon=True);t.start()
        win=Dashboard();win.resize(1400,800);win.show()
        self.assertTrue(server.ready.wait(10));self.assertIsNone(server.error);win.port.setValue(server.port);win.connect_btn.click()
        end=time.monotonic()+20
        while time.monotonic()<end and not (win.state.text()=="CONNECTED" and win.displayed is not None):QtTest.QTest.qWait(50)
        self.assertEqual(win.state.text(),"CONNECTED",win.note.text())
        win.freeze.setChecked(True);QtTest.QTest.qWait(300)
        return win,server,t

    def test_popup_follows_the_pointer_and_closes(self):
        win,server,t=self.dashboard()
        try:
            win.layout_mode.setCurrentText("Grid");win.grid_size.setCurrentText("4");win.grid_domain.setCurrentText("Time waveform");win.render_live()
            self.assertFalse(win.hover_preview.isChecked())
            tile=win.grid_plots[2][0];move(tile);QtTest.QTest.qWait(450)
            self.assertIsNone(win.hover_popup,"nothing happens while the option is off")
            win.hover_preview.setChecked(True)
            move(tile);QtTest.QTest.qWait(100);self.assertTrue(win.hover_popup is None or not win.hover_popup.isVisible(),"waits until the pointer rests")
            QtTest.QTest.qWait(400);pop=win.hover_popup;self.assertIsNotNone(pop);self.assertTrue(pop.isVisible())
            channel=win.ordered()[win.page_number*4+2];self.assertEqual(pop.channel,channel);self.assertTrue(pop.title.text().startswith(f"CH{channel+1:03d}"))
            self.assertTrue(pop.testAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents))
            f,r,*_=win.displayed;wave=getattr(win,"message_wave",None);wave=f.data if wave is None else wave
            tx,ty=pop.time_line.getData();np.testing.assert_allclose(ty,wave[channel][:len(ty)],rtol=1e-6);self.assertGreater(len(tx),100)
            fx,fy=pop.fft_line.getData();np.testing.assert_allclose(fy,r["amplitude"][channel],rtol=1e-6);np.testing.assert_allclose(fx,r["frequency"])
            self.assertEqual(pop.time_plot.getAxis("bottom").labelText,"Time (ms)");self.assertEqual(pop.fft_plot.getAxis("bottom").labelText,"Frequency (Hz)")
            # moving within the graph keeps it open and beside the pointer; leaving closes it at once
            move(tile,20,20);QtTest.QTest.qWait(50);self.assertTrue(pop.isVisible())
            leave(tile);self.assertFalse(pop.isVisible())
            # another tile shows its own channel
            other=win.grid_plots[0][0];move(other);QtTest.QTest.qWait(500);self.assertTrue(pop.isVisible());self.assertEqual(pop.channel,win.ordered()[win.page_number*4])
            # clicking closes it; switching the option off closes it too
            QtWidgets.QApplication.sendEvent(other.viewport(),QtGui.QMouseEvent(QtCore.QEvent.Type.MouseButtonPress,QtCore.QPointF(10,10),other.viewport().mapToGlobal(QtCore.QPointF(10,10)),QtCore.Qt.MouseButton.LeftButton,QtCore.Qt.MouseButton.LeftButton,QtCore.Qt.KeyboardModifier.NoModifier))
            self.assertFalse(pop.isVisible())
            move(other);QtTest.QTest.qWait(500);self.assertTrue(pop.isVisible());win.hover_preview.setChecked(False);self.assertFalse(pop.isVisible())
        finally:win.close();server.stop();t.join(5)

    def test_popup_uses_graph_units_filter_and_overlay_channel(self):
        from live_filter import Spec,design,gain
        win,server,t=self.dashboard()
        try:
            win.hover_preview.setChecked(True);win.layout_mode.setCurrentText("Overlay");win.render_live()
            win.graph_units.setCurrentIndex(2)                                   # m/s²
            f,r,*_=win.displayed;ids=win.selected();wave=getattr(win,"message_wave",None);wave=f.data if wave is None else wave
            move(win.wave);QtTest.QTest.qWait(500);pop=win.hover_popup;self.assertTrue(pop.isVisible());c=pop.channel;self.assertIn(c,ids)
            _,ty=pop.time_line.getData();np.testing.assert_allclose(ty,wave[c][:len(ty)]*G0,rtol=1e-5)
            self.assertEqual(pop.time_plot.getAxis("left").labelText,"m/s²")
            fx,fy=pop.fft_line.getData();np.testing.assert_allclose(fy,r["amplitude"][c]*G0,rtol=1e-5)
            spec=Spec("Low-pass",5000,channels=(c,));win.set_filter(spec);pop.refresh()
            sos=design(spec,f.fs);_,fy=pop.fft_line.getData();np.testing.assert_allclose(fy,r["amplitude"][c]*G0*gain(sos,r["frequency"],f.fs),rtol=1e-5,atol=1e-9)
            self.assertIn("LP 5000 Hz",pop.time_plot.getAxis("left").labelText)
            win.graph_units.setCurrentIndex(3);pop.refresh()                      # dB re 1 m/s²: spectrum is a level, waveform stays m/s²
            _,fy=pop.fft_line.getData();expected=20*np.log10(np.maximum(r["amplitude"][c]*G0*gain(sos,r["frequency"],f.fs),1e-30));np.testing.assert_allclose(fy,expected,rtol=1e-5)
            self.assertEqual(pop.time_plot.getAxis("left").labelText.split(" ")[0],"m/s²")
            # new data redraws the open popup
            before=pop.time_line.getData()[1].copy();win.message_wave=(wave*2).astype(np.float32);win.render_live()
            np.testing.assert_allclose(pop.time_line.getData()[1],before*2,rtol=1e-5)
        finally:win.close();server.stop();t.join(5)

    def test_option_is_saved_in_the_layout(self):
        win,server,t=self.dashboard()
        try:
            win.hover_preview.setChecked(True)
            with tempfile.TemporaryDirectory() as tmp:
                path=pathlib.Path(tmp)/"layout.json";win.menus.write_layout(path)
                win.hover_preview.setChecked(False);win.menus.read_layout(path);self.assertTrue(win.hover_preview.isChecked())
        finally:win.close();server.stop();t.join(5)


if __name__=="__main__":unittest.main()
