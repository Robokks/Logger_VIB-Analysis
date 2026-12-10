"""Real Windows DLL/TCP graph and menu regression; capture actual Qt widgets."""
import os,pathlib,sys,tempfile,threading,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
from PySide6 import QtWidgets,QtCore,QtTest
from dashboard import Dashboard
from wave_tcp import Server
from test_dashboard_review import wait,capture
class TestGraphMenus(unittest.TestCase):
    def test_dialog_menu_layout(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        s=Server(port=0,channels=4);t=threading.Thread(target=s.serve,daemon=True);t.start()
        w=Dashboard();w.resize(1450,920);w.show()
        try:
            self.assertTrue(s.ready.wait(10));w.port.setValue(s.port);w.menus.actions["connect"].trigger()
            self.assertTrue(wait(lambda:w.displayed is not None and w.displayed[1]["amplitude"] is not None),w.note.text())
            self.assertFalse(w.menus.actions["connect"].isEnabled())
            w.menus.actions["channels"].trigger();self.assertEqual(w.nav.currentIndex(),5)
            w.menus.actions["mode0"].trigger();self.assertEqual(w.nav.currentIndex(),0)
            w.menus.actions["grid8"].trigger();self.assertEqual(w.grid_size.currentText(),"8")
            w.menus.actions["overlay"].trigger();self.assertEqual(w.layout_mode.currentText(),"Overlay")
            w.menus.actions["panel"].trigger();self.assertTrue(w.channel_panel.isHidden());w.menus.actions["panel"].trigger();self.assertFalse(w.channel_panel.isHidden())
            w.menus.actions["theme"].trigger();self.assertEqual(w.theme.currentText(),"Dark");w.menus.actions["theme"].trigger()
            self.assertTrue(all(not a.shortcut().isEmpty() for a in w.menus.actions.values()))
            QtTest.QTest.mouseDClick(w.spec.viewport(),QtCore.Qt.MouseButton.LeftButton,pos=QtCore.QPoint(100,100))
            self.assertTrue(wait(lambda:w.graphs.dialog is not None and w.graphs.dialog.isVisible()))
            dlg=w.graphs.dialog;self.assertEqual(dlg.tabs.count(),4)
            dlg.title.setText("Measured spectrum");dlg.legend.setChecked(True);dlg.axes["x"]["auto"].setChecked(False);dlg.axes["x"]["min"].setText("100");dlg.axes["x"]["max"].setText("5000")
            dlg.axes["y"]["mode"].setCurrentText("dB");dlg.rows[0][2].setText("Reference signal")
            dlg.cursor_rows[0][0].setChecked(True);dlg.cursor_rows[0][1].setChecked(True);dlg.cursor_rows[1][0].setChecked(True);dlg.cursor_rows[1][2].setText("2000")
            self.assertTrue(dlg.apply_changes(),dlg.error.text());QtTest.QTest.qWait(150)
            self.assertEqual(w.spec.plotItem.titleLabel.text,"Measured spectrum")
            self.assertAlmostEqual(w.spec.viewRange()[0][0],100,delta=1)
            self.assertIn("Δx",w.graphs.items[w.spec]["readout"].toPlainText())
            for i in range(4):dlg.tabs.setCurrentIndex(i);capture(dlg,f"graph-properties-{i+1}")
            dlg.title.setText("Cancelled");dlg.reject();self.assertEqual(w.graphs.config(w.spec)["title"],"Measured spectrum")
            with tempfile.TemporaryDirectory() as d:
                path=pathlib.Path(d)/"layout.json";w.menus.write_layout(path);w.graphs.settings.clear();w.menus.read_layout(path)
                self.assertEqual(w.graphs.config(w.spec)["title"],"Measured spectrum");self.assertEqual(w.graphs.config(w.spec)["y"]["mode"],"dB")
                w.menus.write_csv(w.spec,pathlib.Path(d)/"graph.csv");self.assertGreater((pathlib.Path(d)/"graph.csv").stat().st_size,100)
            for i,act in enumerate(w.menuBar().actions()):
                m=act.menu();m.popup(w.menuBar().mapToGlobal(QtCore.QPoint(10,30)));QtTest.QTest.qWait(100);capture(m,f"menu-{i+1}");m.hide()
            w.graphs.open(w.spec);dlg=w.graphs.dialog;dlg.reset_fields();self.assertTrue(dlg.apply_changes());self.assertEqual(w.graphs.config(w.spec)["title"],"");dlg.reject()
            w.menus.actions["disconnect"].trigger();self.assertTrue(wait(lambda:not w.worker.isRunning(),8));QtTest.QTest.qWait(100);self.assertTrue(w.menus.actions["connect"].isEnabled())
        finally:
            if w.graphs.dialog:w.graphs.dialog.close()
            w.close();s.stop();t.join(5)
if __name__=="__main__":unittest.main(verbosity=2)
