"""Analysis tabs work after connecting on Live monitor, with several channels plotted."""
import os,pathlib,sys,threading,time,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtWidgets,QtTest,QtCore,QtGui
from dashboard import Dashboard
from wave_tcp import Server
def wait(done,seconds=20):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        QtTest.QTest.qWait(50)
        if done():return True
    return False
def points(line):
    x,y=line.getData();return 0 if y is None else int(np.isfinite(y).sum())
class TestLiveTabs(unittest.TestCase):
    def run_signal(self,signal,page,check):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        server=Server(port=0,channels=8,signal_mode=signal);t=threading.Thread(target=server.serve,daemon=True);t.start()
        win=Dashboard();win.resize(1480,900);win.show()
        try:
            self.assertTrue(server.ready.wait(10));self.assertIsNone(server.error);win.port.setValue(server.port)
            win.connect_btn.click()
            self.assertTrue(wait(lambda:win.state.text()=="CONNECTED" and win.displayed is not None),win.note.text())
            for i in range(4):win.table.item(i,0).setCheckState(QtCore.Qt.CheckState.Checked)
            win.nav.setCurrentIndex(page)
            check(win)
            self.assertEqual(win.state.text(),"CONNECTED",win.note.text());self.assertEqual(win.worker.pipeline.analysis_failure,"")
            out=pathlib.Path("ui-screenshots");out.mkdir(exist_ok=True);self.assertTrue(win.grab().save(str(out/f"live-tab-{page}.png")))
        finally:win.close();server.stop();t.join(5)
    def curves(self,win,plot,main,minimum=2):
        lines=[main,*win.pools.get(plot,{}).values()]
        return len(lines)==4 and all(points(x)>=minimum for x in lines)
    def test_random_frf(self):
        def check(win):
            win.random_product.setCurrentText("FRF H1 magnitude")
            for plot,main in ((win.psd,win.psd_line),(win.frf,win.frf_line),(win.coherence,win.coherence_line)):
                self.assertTrue(wait(lambda:self.curves(win,plot,main)),win.note.text())
            self.assertTrue(wait(lambda:win.worker.pipeline.received>20))
            y=win.pools[win.coherence][1].getData()[1];self.assertGreater(np.median(y),.9);self.assertLessEqual(y.max(),1.)
            win.table.item(1,0).setCheckState(QtCore.Qt.CheckState.Unchecked);QtTest.QTest.qWait(200)
            self.assertEqual(sorted(win.pools[win.coherence]),[2,3])
            win.table.item(1,0).setCheckState(QtCore.Qt.CheckState.Checked)
        self.run_signal("Broadband random",1,check)
    def test_swept_sine(self):
        def check(win):
            self.assertTrue(wait(lambda:len(win.sine_history)>30),win.sine_values.text())
            self.assertTrue(wait(lambda:self.curves(win,win.sine_plot,win.sine_line,20)))
            before=len(win.sine_history)
            # A full 4 s sweep, including both turnarounds, must never empty the plot.
            end=time.monotonic()+5
            while time.monotonic()<end:
                QtTest.QTest.qWait(50);self.assertGreater(points(win.sine_line),20)
            hz=[a for a,b in win.sine_history];self.assertGreater(len(hz),before);self.assertGreater(max(hz)-min(hz),500)
        self.run_signal("Swept sine",2,check)
    def test_transient(self):
        def check(win):
            self.assertTrue(wait(lambda:win.srs_last is not None and win.srs_last[1].state==2),win.shock_values.text())
            self.assertTrue(wait(lambda:self.curves(win,win.srs,win.srs_line)));self.assertTrue(self.curves(win,win.event_wave,win.event_wave_line))
            first=win.srs_last[1].trigger_sample
            self.assertTrue(wait(lambda:win.srs_last[1].trigger_sample>first),"pulse did not re-trigger")
            win.table.item(1,0).setCheckState(QtCore.Qt.CheckState.Unchecked);win.table.item(2,0).setCheckState(QtCore.Qt.CheckState.Unchecked);win.table.item(3,0).setCheckState(QtCore.Qt.CheckState.Unchecked)
            self.assertTrue(wait(lambda:win.pools.get(win.srs,{})=={} and points(win.srs_residual)>1))
            for i in range(4):win.table.item(i,0).setCheckState(QtCore.Qt.CheckState.Checked)
            QtTest.QTest.qWait(300)
        self.run_signal("Shock / transient",3,check)
    def test_capture_now_on_fixed_tones(self):
        def check(win):
            QtTest.QTest.qWait(500);win.capture_now()
            self.assertTrue(wait(lambda:win.srs_last is not None and win.srs_last[1].state==2),win.shock_values.text())
        self.run_signal("Fixed tones",3,check)
    def drag(self,source,row,target):
        """Send the real mime data of a dragged row to a graph viewport."""
        items=[source.item(row,0)] if isinstance(source,QtWidgets.QTableWidget) else [source.item(row)]
        data=source.mimeData(items);view=target.viewport();pos=QtCore.QPointF(view.rect().center())
        for kind in (QtGui.QDragEnterEvent,QtGui.QDropEvent):
            event=kind(pos.toPoint() if kind is QtGui.QDragEnterEvent else pos,QtCore.Qt.DropAction.CopyAction,data,QtCore.Qt.MouseButton.LeftButton,QtCore.Qt.KeyboardModifier.NoModifier)
            QtWidgets.QApplication.sendEvent(view,event);self.assertTrue(event.isAccepted())
        QtTest.QTest.qWait(100)
    def test_drag_and_drop(self):
        def check(win):
            win.none_btn.click();self.assertEqual(win.selected(),[])
            win.nav.setCurrentIndex(1);items=win.channel_lists[0];self.assertEqual(items.count(),8)
            self.drag(items,4,win.psd);self.drag(items,6,win.coherence);self.assertEqual(win.selected(),[4,6])
            self.assertTrue(wait(lambda:sorted(win.pools.get(win.psd,{}))==[4,6]))
            items.item(4).setCheckState(QtCore.Qt.CheckState.Unchecked);QtTest.QTest.qWait(100)
            self.assertEqual(win.selected(),[6]);self.assertEqual(sorted(win.pools[win.psd]),[6])
            win.nav.setCurrentIndex(0);self.drag(win.table,2,win.wave);self.assertEqual(win.selected(),[2,6])
            win.layout_mode.setCurrentText("Grid");win.grid_size.setCurrentText("4");QtTest.QTest.qWait(150)
            title=lambda k:win.grid_plots[k][0].plotItem.titleLabel.text
            self.drag(win.table,7,win.grid_plots[0][0]);self.assertEqual(win.selected(),[6,7]);self.assertTrue(title(0).startswith("CH008"));self.assertTrue(title(1).startswith("CH007"))
            self.drag(win.table,0,win.grid_plots[3][0]);self.assertEqual(win.selected(),[0,6,7]);self.assertTrue(title(2).startswith("CH001"))
            self.drag(win.table,6,win.grid_plots[0][0]);self.assertTrue(title(0).startswith("CH007"));self.assertTrue(title(1).startswith("CH008"))
        self.run_signal("Broadband random",0,check)
    def test_enlarge_several_graphs(self):
        def check(win):
            self.assertTrue(wait(lambda:self.curves(win,win.psd,win.psd_line)))
            button=win.enlarge_buttons[win.psd]
            # The real mouse may already rest on the graph, so leave it first.
            QtWidgets.QApplication.sendEvent(win.psd,QtCore.QEvent(QtCore.QEvent.Type.Leave));self.assertFalse(button.isVisible())
            QtWidgets.QApplication.sendEvent(win.psd,QtCore.QEvent(QtCore.QEvent.Type.Enter));self.assertTrue(button.isVisible())
            button.click();second=win.enlarge(win.coherence);button.click()
            self.assertEqual(len(win.enlarged()),2,"clicking again must reuse the window")
            first=next(w for w in win.enlarged() if w.source is win.psd)
            self.assertTrue(wait(lambda:len(first.curves)==4 and len(second.curves)==4))
            self.assertEqual(first.shown,["CH001","CH002","CH003","CH004"])
            old=first.curves[0].yData.copy();self.assertTrue(wait(lambda:not np.array_equal(old,first.curves[0].yData)),"large graph is not live")
            out=pathlib.Path("ui-screenshots");out.mkdir(exist_ok=True);self.assertTrue(first.grab().save(str(out/"enlarged-psd.png")))
            # Another tab switches the analysis: the large coherence graph keeps its last curves.
            win.nav.setCurrentIndex(2);QtTest.QTest.qWait(700);self.assertEqual(len(second.curves),4);self.assertIn("no new data",second.windowTitle())
            first.close();second.close();QtTest.QTest.qWait(100);self.assertEqual(win.enlarged(),[])
            win.nav.setCurrentIndex(0);win.layout_mode.setCurrentText("Grid");QtTest.QTest.qWait(200)
            tile=win.enlarge(win.grid_plots[0][0]);QtTest.QTest.qWait(200);self.assertEqual(len(tile.curves),1)
            win.grid_size.setCurrentText("1");QtTest.QTest.qWait(500);self.assertEqual(win.enlarged(),[])
        self.run_signal("Broadband random",1,check)
if __name__=="__main__":unittest.main(verbosity=2)
