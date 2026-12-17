"""Live graph units: g, m/s² and dB levels are display-only conversions of channel data."""
import math,os,pathlib,sys,threading,time,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from acceleration_units import G0,GRAPH_UNITS,graph_scale,si_factor


class TestGraphScale(unittest.TestCase):
    def test_options(self):
        self.assertEqual(GRAPH_UNITS[:4],("Channel unit","g","m/s²","dB re 1 m/s²"))

    def test_channel_unit_and_non_acceleration_unchanged(self):
        self.assertIsNone(graph_scale("g","Unknown",0,"amp"))
        self.assertIsNone(graph_scale("V","Unknown",2,"amp"))
        self.assertIsNone(graph_scale("raw","Unknown",2,"amp"))

    def test_linear_units(self):
        self.assertEqual(graph_scale("g","Unknown",1,"time"),(1.0,False,"g"))
        scale,level,label=graph_scale("g","Unknown",2,"amp")
        self.assertAlmostEqual(scale,G0);self.assertFalse(level);self.assertEqual(label,"m/s²")
        self.assertEqual(graph_scale("m/s²","Unknown",1,"amp")[0],1/G0)
        self.assertAlmostEqual(graph_scale("g","Unknown",2,"psd")[0],G0**2)
        self.assertEqual(graph_scale("m/s²","Unknown",2,"psd")[2],"(m/s²)²/Hz")
        self.assertEqual(graph_scale("g","Unknown",1,"psd")[2],"g²/Hz")

    def test_raw_channels_use_selected_input_unit(self):
        self.assertAlmostEqual(si_factor("raw","g"),G0)
        self.assertEqual(si_factor("raw","m/s²"),1.0)
        self.assertEqual(graph_scale("raw","g",1,"time")[0],1.0)

    def test_decibel_levels(self):
        scale,level,label=graph_scale("g","Unknown",3,"amp")
        self.assertTrue(level);self.assertEqual(label,"dB re 1 m/s²")
        self.assertAlmostEqual(20*math.log10(scale),20*math.log10(G0))
        scale,level,label=graph_scale("m/s²","Unknown",4,"amp")
        self.assertAlmostEqual(20*math.log10(scale),120.0);self.assertEqual(label,"dB re 1 µm/s²")
        scale,level,label=graph_scale("g","Unknown",3,"psd")
        self.assertAlmostEqual(10*math.log10(scale),20*math.log10(G0));self.assertEqual(label,"dB re 1 (m/s²)²/Hz")
        self.assertEqual(graph_scale("m/s²","Unknown",4,"psd")[2],"dB re 1 (µm/s²)²/Hz")

    def test_waveform_cannot_be_a_level(self):
        scale,level,label=graph_scale("g","Unknown",3,"time")
        self.assertAlmostEqual(scale,G0);self.assertFalse(level);self.assertEqual(label,"m/s²")

    def test_older_db_option_applies_to_linear_units(self):
        self.assertEqual(graph_scale("g","Unknown",1,"amp",True),(1.0,True,"dB re 1 g"))
        self.assertEqual(graph_scale("g","Unknown",1,"amp",False),(1.0,False,"g"))


class TestGraphUnitsDashboard(unittest.TestCase):
    def test_plotted_data_follow_units(self):
        from PySide6 import QtWidgets,QtTest,QtCore
        from dashboard import Dashboard
        from wave_tcp import Server
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        server=Server(port=0,channels=4,signal_mode="Broadband random");t=threading.Thread(target=server.serve,daemon=True);t.start()
        win=Dashboard();win.resize(1400,800);win.show()
        def wait(done,seconds=20):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                QtTest.QTest.qWait(50)
                if done():return True
            return False
        try:
            self.assertTrue(server.ready.wait(10));self.assertIsNone(server.error);win.port.setValue(server.port)
            win.connect_btn.click()
            self.assertTrue(wait(lambda:win.state.text()=="CONNECTED" and win.displayed is not None),win.note.text())
            win.layout_mode.setCurrentText("Overlay")
            win.freeze.setChecked(True);QtTest.QTest.qWait(300)
            f,r,*_=win.displayed;c=win.channel.currentIndex();c=max(c,0)
            self.assertEqual(win.units[c],"g")
            wave=getattr(win,"message_wave",None);wave=f.data if wave is None else wave
            for mode,factor in ((1,1.0),(2,G0)):
                win.graph_units.setCurrentIndex(mode)
                x,y=win.wave_line.getData();self.assertEqual(len(y),min(len(wave[c]),len(y)))
                np.testing.assert_allclose(y,wave[c][:len(y)]*factor,rtol=1e-5,atol=1e-9)
                _,s=win.spec_line.getData();np.testing.assert_allclose(s,r["amplitude"][c]*factor,rtol=1e-9)
            self.assertEqual(win.wave.getAxis("left").labelText,"m/s²")
            win.graph_units.setCurrentIndex(3)
            _,s=win.spec_line.getData()
            expected=20*np.log10(np.maximum(r["amplitude"][c]*G0,1e-30))
            np.testing.assert_allclose(s,expected,rtol=1e-6)
            self.assertEqual(win.spec.getAxis("left").labelText,"dB re 1 m/s²")
            self.assertEqual(win.wave.getAxis("left").labelText,"m/s²")
            self.assertIn("dB re 1 m/s²",win.cursor_value.text())
            win.graph_units.setCurrentIndex(4)
            _,s=win.spec_line.getData()
            np.testing.assert_allclose(s,expected+120,rtol=1e-6)
            win.graph_units.setCurrentIndex(0)
            _,s=win.spec_line.getData();np.testing.assert_allclose(s,r["amplitude"][c],rtol=1e-12)
            self.assertEqual(win.wave.getAxis("left").labelText,"g")
        finally:win.close();server.stop();t.join(5)


if __name__=="__main__":unittest.main()
