"""The last used settings come back at the next start."""
import json,os,pathlib,sys,tempfile,threading,time,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
from PySide6 import QtCore,QtTest,QtWidgets
import persist
from live_filter import Spec


def app():return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class TestPersist(unittest.TestCase):
    def setUp(self):
        app();self.tmp=tempfile.TemporaryDirectory();self.ini=str(pathlib.Path(self.tmp.name)/"settings.ini");os.environ["VIB_SETTINGS_FILE"]=self.ini
    def tearDown(self):
        os.environ.pop("VIB_SETTINGS_FILE",None);self.tmp.cleanup()
    def stored(self):
        return json.loads(str(persist.store().value(persist.KEY,"") or "null"))
    def dashboard(self):
        from dashboard import Dashboard
        return Dashboard()

    def test_round_trip(self):
        a=self.dashboard()
        self.assertFalse(a.restore_settings(),"first run: nothing saved yet")
        self.assertEqual(a.transport.currentText(),"TCP VIB1")
        a.transport.setCurrentText("JKI SGL");a.host.setText("10.0.0.7");a.port.setValue(6000);a.jki_rate.setValue(25600);a.jki_auto.setChecked(False);a.jki_order.setCurrentIndex(1)
        a.fft.setCurrentText("4096");a.overlap.setValue(25);a.avg.setValue(12);a.window.setCurrentIndex(2);a.analysis.setCurrentText("Swept sine");a.sine_lo.setValue(700)
        a.event_folder.setText("D:/Captures");a.event_storage.setCurrentText("Raw voltage");a.event_seconds.setValue(120);a.stats_interval.setValue(2.5);a.stats_on.setChecked(False)
        for j,value in ((3,"g"),(7,"0.1")):a.config.item(0,j).setText(value)
        a.theme.setCurrentText("Dark");a.layout_mode.setCurrentText("Grid");a.grid_size.setCurrentText("16");a.graph_units.setCurrentIndex(2);a.hover_preview.setChecked(True)
        a.set_filter(Spec("Band-pass",200,900,3,(1,2)));a.range_high.setValue(8000);a.db.setChecked(True)
        a.close()
        b=self.dashboard()
        try:
            self.assertTrue(b.restore_settings())
            self.assertEqual((b.transport.currentText(),b.host.text(),b.port.value(),b.jki_rate.value(),b.jki_auto.isChecked(),b.jki_order.currentIndex()),("JKI SGL","10.0.0.7",6000,25600,False,1))
            self.assertEqual((b.fft.currentText(),b.overlap.value(),b.avg.value(),b.window.currentIndex(),b.analysis.currentText(),b.sine_lo.value()),("4096",25,12,2,"Swept sine",700))
            self.assertEqual((b.event_folder.text(),b.event_storage.currentText(),b.event_seconds.value(),b.stats_interval.value(),b.stats_on.isChecked()),("D:/Captures","Raw voltage",120,2.5,False))
            self.assertEqual((b.config.item(0,3).text(),b.config.item(0,7).text()),("g","0.1"))
            self.assertEqual((b.theme.currentText(),b.layout_mode.currentText(),b.grid_size.currentText(),b.graph_units.currentIndex(),b.hover_preview.isChecked()),("Dark","Grid","16",2,True))
            self.assertEqual(b.filter_spec,Spec("Band-pass",200,900,3,(1,2)));self.assertEqual((b.range_high.value(),b.db.isChecked()),(8000,True))
        finally:b.close()

    def test_graph_units_can_be_set_before_connecting(self):
        d=self.dashboard()
        try:
            d.graph_units.setCurrentIndex(2);self.assertEqual(d.unit_hint(),"");self.assertEqual(d.graph_scale(0,"time")[2],"m/s²")
        finally:d.close()

    def test_nothing_is_saved_unless_a_launcher_asked(self):
        a=self.dashboard();a.transport.setCurrentText("JKI SGL");a.close()
        self.assertIsNone(self.stored(),"plain Dashboard() (tests, scripts) must not write the user's settings")

    def test_reset_keeps_defaults_but_saves_from_now_on(self):
        a=self.dashboard();a.restore_settings();a.transport.setCurrentText("JKI SGL");a.host.setText("1.2.3.4");a.close()
        b=self.dashboard();self.assertFalse(b.restore_settings(load=False));self.assertEqual(b.transport.currentText(),"TCP VIB1");b.host.setText("5.6.7.8");b.close()
        c=self.dashboard();self.assertTrue(c.restore_settings());self.assertEqual(c.host.text(),"5.6.7.8");c.close()

    def test_damaged_or_foreign_settings_are_skipped(self):
        for text in ("not json","[]",'{"version":99}','{"version":1,"setup":{"port":"x","transport":5,"fft":true,"jki_order":99,"host":3},"channels":[[1]],"layout":{"version":1}}'):
            persist.store().setValue(persist.KEY,text);persist.store().sync()
            d=self.dashboard()
            try:
                d.restore_settings();self.assertEqual((d.transport.currentText(),d.host.text(),d.port.value()),("TCP VIB1","127.0.0.1",5501),text[:30])
                self.assertEqual(d.config.item(0,3).text(),"g")
            finally:d.close()

    def test_settings_are_saved_when_connecting(self):
        from wave_tcp import Server
        server=Server(port=0,channels=4,signal_mode="Broadband random");t=threading.Thread(target=server.serve,daemon=True);t.start()
        win=self.dashboard()
        try:
            self.assertTrue(server.ready.wait(10));win.restore_settings();win.port.setValue(server.port);win.jki_rate.setValue(44100)
            self.assertIsNone(self.stored());win.connect_btn.click()
            data=self.stored();self.assertEqual((data["setup"]["port"],data["setup"]["jki_rate"],data["setup"]["transport"]),(server.port,44100,"TCP VIB1"))
            self.assertEqual(len(data["channels"]),160)
            end=time.monotonic()+20
            while time.monotonic()<end and win.displayed is None:QtTest.QTest.qWait(50)
        finally:win.close();server.stop();t.join(5)


if __name__=="__main__":unittest.main()
