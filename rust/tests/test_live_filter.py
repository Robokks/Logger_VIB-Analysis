"""Display-only channel filter for the live graphs, and the channel list filter."""
import os,pathlib,sys,tempfile,threading,time,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
import live_filter
from live_filter import Spec

FS=51200.


def tone(f,n=8192,fs=FS):
    return np.sin(2*np.pi*f*np.arange(n)/fs)


def rms(x):
    x=np.asarray(x,dtype=float);x=x[len(x)//4:3*len(x)//4]
    return float(np.sqrt(np.mean(x**2)))


class TestFilterMath(unittest.TestCase):
    def test_validation(self):
        for bad in (Spec("Nope"),Spec("Low-pass",0),Spec("Low-pass",-5),Spec("Band-pass",2000,1000),Spec("Low-pass",100,order=0),Spec("Low-pass",100,order=9),Spec("Low-pass",float("nan"))):
            with self.subTest(bad=bad),self.assertRaises(ValueError):live_filter.validate(bad)
        with self.assertRaises(ValueError):live_filter.validate(Spec("Low-pass",30000),FS)
        live_filter.validate(Spec("Off"),FS);live_filter.validate(Spec("Band-pass",100,2000),FS)
        self.assertIsNone(live_filter.design(Spec("Off"),FS))

    def test_low_pass_passes_low_and_rejects_high(self):
        sos=live_filter.design(Spec("Low-pass",500),FS)
        self.assertAlmostEqual(rms(live_filter.apply(sos,tone(100)))/rms(tone(100)),1.0,delta=.01)
        self.assertLess(rms(live_filter.apply(sos,tone(5000)))/rms(tone(5000)),1e-3)

    def test_high_pass_and_band_filters(self):
        hp=live_filter.design(Spec("High-pass",2000),FS)
        self.assertLess(rms(live_filter.apply(hp,tone(100,16384)))/rms(tone(100,16384)),1e-3)
        self.assertAlmostEqual(rms(live_filter.apply(hp,tone(10000)))/rms(tone(10000)),1.0,delta=.01)
        bp=live_filter.design(Spec("Band-pass",800,1200),FS)
        self.assertAlmostEqual(rms(live_filter.apply(bp,tone(1000,16384)))/rms(tone(1000,16384)),1.0,delta=.03)
        self.assertLess(rms(live_filter.apply(bp,tone(100,16384))),.01);self.assertLess(rms(live_filter.apply(bp,tone(10000))),.01)
        bs=live_filter.design(Spec("Band-stop",800,1200),FS)
        self.assertLess(rms(live_filter.apply(bs,tone(1000,16384)))/rms(tone(1000,16384)),.05)
        self.assertAlmostEqual(rms(live_filter.apply(bs,tone(100,16384)))/rms(tone(100,16384)),1.0,delta=.02)

    def test_spectrum_response_matches_waveform_filtering(self):
        for spec in (Spec("Low-pass",1500),Spec("High-pass",700,order=2),Spec("Band-pass",900,1800,order=3)):
            sos=live_filter.design(spec,FS)
            for f in (300,1000,2500):
                x=tone(f,16384);measured=rms(live_filter.apply(sos,x))/rms(x)
                self.assertAlmostEqual(float(live_filter.gain(sos,[f],FS)[0]),measured,delta=.02,msg=f"{spec} {f} Hz")

    def test_cutoff_is_minus_six_db_zero_phase(self):
        sos=live_filter.design(Spec("Low-pass",1000),FS)
        self.assertAlmostEqual(20*np.log10(float(live_filter.gain(sos,[1000],FS)[0])),-6.02,delta=.05)

    def test_zero_phase_and_dtype(self):
        sos=live_filter.design(Spec("Low-pass",2000),FS);x=tone(500).astype(np.float32);y=live_filter.apply(sos,x)
        self.assertEqual(y.dtype,np.float32);self.assertAlmostEqual(float(np.corrcoef(x[2000:6000],y[2000:6000])[0,1]),1.0,places=4)

    def test_short_block_is_returned_unchanged(self):
        sos=live_filter.design(Spec("Low-pass",100),FS);x=np.arange(5,dtype=np.float32)
        np.testing.assert_array_equal(live_filter.apply(sos,x),x)
        y=live_filter.apply(sos,np.random.randn(3,40).astype(np.float32));self.assertEqual(y.shape,(3,40))


class TestFilterDashboard(unittest.TestCase):
    def dashboard(self):
        from PySide6 import QtWidgets,QtTest
        from dashboard import Dashboard
        from wave_tcp import Server
        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        server=Server(port=0,channels=4,signal_mode="Broadband random");t=threading.Thread(target=server.serve,daemon=True);t.start()
        win=Dashboard();win.resize(1400,800);win.show()
        def wait(done,seconds=20):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                QtTest.QTest.qWait(50)
                if done():return True
            return False
        self.assertTrue(server.ready.wait(10));self.assertIsNone(server.error);win.port.setValue(server.port)
        win.connect_btn.click();self.assertTrue(wait(lambda:win.state.text()=="CONNECTED" and win.displayed is not None),win.note.text())
        return win,server,t,wait

    def test_filter_changes_graphs_only(self):
        win,server,t,wait=self.dashboard()
        try:
            win.layout_mode.setCurrentText("Overlay");win.freeze.setChecked(True);wait(lambda:False,.3)
            f,r,*_=win.displayed;c=max(win.channel.currentIndex(),0)
            wave=getattr(win,"message_wave",None);wave=f.data if wave is None else wave
            _,raw_spec=win.spec_line.getData();_,raw_wave=win.wave_line.getData()
            np.testing.assert_allclose(raw_spec,r["amplitude"][c],rtol=1e-6)
            spec=Spec("Low-pass",5000);win.set_filter(spec)
            self.assertEqual(win.filter_btn.text(),"Filter: LP 5000 Hz")
            sos=live_filter.design(spec,f.fs)
            _,s=win.spec_line.getData();gain=live_filter.gain(sos,r["frequency"],f.fs)
            np.testing.assert_allclose(s,r["amplitude"][c]*gain,rtol=1e-5,atol=1e-9)
            self.assertLess(s[-1],raw_spec[-1]*1e-3)
            _,w=win.wave_line.getData();expected=live_filter.apply(sos,wave[c])
            np.testing.assert_allclose(w,expected[:len(w)],rtol=1e-4,atol=1e-6)
            self.assertIn("LP 5000 Hz",win.wave.getAxis("left").labelText);self.assertIn("LP 5000 Hz",win.spec.getAxis("left").labelText)
            self.assertIn("g",win.cursor_value.text())
            # Source data, statistics and exports are untouched.
            np.testing.assert_array_equal(win.displayed[0].data,f.data);self.assertIs(win.displayed[1],r)
            win.set_filter(Spec("Off"));_,s=win.spec_line.getData();np.testing.assert_allclose(s,raw_spec,rtol=1e-6)
            self.assertEqual(win.filter_btn.text(),"Filter: Off");self.assertNotIn("LP",win.wave.getAxis("left").labelText)
            # A cutoff above Nyquist is refused by the dialog and ignored (not crashed) by the display.
            win.set_filter(Spec("Low-pass",f.fs));_,s=win.spec_line.getData();np.testing.assert_allclose(s,raw_spec,rtol=1e-6);self.assertIn("Filter inactive",win.note.text())
        finally:win.close();server.stop();t.join(5)

    def test_filter_only_on_chosen_channels(self):
        from PySide6 import QtCore
        win,server,t,wait=self.dashboard()
        try:
            win.layout_mode.setCurrentText("Overlay")
            for i in range(4):win.table.item(i,0).setCheckState(QtCore.Qt.CheckState.Checked)
            win.freeze.setChecked(True);wait(lambda:False,.3)
            f,r,*_=win.displayed;ids=win.selected();focus=win.channel.currentIndex();focus=focus if focus in ids else ids[0]
            other=next(i for i in ids if i!=focus);third=next(i for i in ids if i not in (focus,other))
            wave=getattr(win,"message_wave",None);wave=f.data if wave is None else wave
            spec=Spec("Low-pass",5000,channels=(other,));win.set_filter(spec)
            self.assertEqual(win.filter_btn.text(),"Filter: LP 5000 Hz (1 ch)");self.assertIn(f"CH{other+1:03d}",win.filter_btn.toolTip())
            gain=live_filter.gain(live_filter.design(spec,f.fs),r["frequency"],f.fs)
            _,filtered=win.extra_curves[other][1].getData();np.testing.assert_allclose(filtered,r["amplitude"][other]*gain,rtol=1e-5,atol=1e-9)
            _,untouched=win.extra_curves[third][1].getData();np.testing.assert_allclose(untouched,r["amplitude"][third],rtol=1e-6)
            _,focus_spec=win.spec_line.getData();np.testing.assert_allclose(focus_spec,r["amplitude"][focus],rtol=1e-6)
            _,w=win.extra_curves[other][0].getData();np.testing.assert_allclose(w,live_filter.apply(live_filter.design(spec,f.fs),wave[other])[:len(w)],rtol=1e-4,atol=1e-6)
            _,w=win.extra_curves[third][0].getData();np.testing.assert_allclose(w,wave[third][:len(w)],rtol=1e-6)
            # the axis label only names the filter on filtered channels (grid shows one channel per tile)
            self.assertIn("LP 5000 Hz",win.unit_label(other,"time"));self.assertNotIn("LP",win.unit_label(third,"time"))
            self.assertTrue(win.filter_applies(other));self.assertFalse(win.filter_applies(third))
            # dialog: "Channels ticked" and "Focus channel" scopes
            win.open_filter();d=win.filter_dialog;d.kind.setCurrentText("High-pass");d.f1.setValue(100)
            d.scope_box.setCurrentIndex(1);d.apply();self.assertEqual(win.filter_spec.channels,tuple(ids))
            d.scope_box.setCurrentIndex(2);d.apply();self.assertEqual(win.filter_spec.channels,(win.channel.currentIndex(),))
            for i in range(win.table.rowCount()):win.table.item(i,0).setCheckState(QtCore.Qt.CheckState.Unchecked)
            d.scope_box.setCurrentIndex(1);before=win.filter_spec;d.apply();self.assertIn("Tick at least one",d.status.text());self.assertEqual(win.filter_spec,before)
            d.scope_box.setCurrentIndex(0);d.apply();self.assertEqual(win.filter_spec.channels,())
            with self.assertRaises(ValueError):live_filter.validate(Spec("Low-pass",100,channels=(1,1)))
            with self.assertRaises(ValueError):live_filter.validate(Spec("Low-pass",100,channels=(200,)))
        finally:win.close();server.stop();t.join(5)

    def test_units_explain_themselves_for_voltage_channels(self):
        win,server,t,wait=self.dashboard()
        try:
            win.layout_mode.setCurrentText("Overlay");win.freeze.setChecked(True);wait(lambda:False,.3)
            f,r,*_=win.displayed;c=max(win.channel.currentIndex(),0)
            original=list(win.units)
            for i in range(len(win.units)):win.units[i]="V"
            win.graph_units.setCurrentIndex(1)
            _,s=win.spec_line.getData();np.testing.assert_allclose(s,r["amplitude"][c],rtol=1e-6)   # nothing to convert: unchanged
            self.assertIn("no conversion",win.spec.getAxis("left").labelText)
            self.assertIn("not g or m/s²",win.note.text());self.assertIn("Set unit / sensitivity",win.note.text())
            win.units[:]=original;win.render_live();self.assertEqual(win.unit_hint(),"")
            _,s=win.spec_line.getData();np.testing.assert_allclose(s,r["amplitude"][c],rtol=1e-6);self.assertNotIn("no conversion",win.spec.getAxis("left").labelText)
        finally:win.close();server.stop();t.join(5)

    def test_set_unit_sensitivity_dialog(self):
        from unittest import mock
        from PySide6 import QtCore,QtWidgets
        from dashboard import Dashboard
        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        win=Dashboard()
        try:
            rows=win.channel_rows();self.assertEqual(rows[0][3],"g")
            for i in range(160):win.config.item(i,3).setText("V")
            with mock.patch.object(QtWidgets.QDialog,"exec",return_value=QtWidgets.QDialog.DialogCode.Accepted):win.set_unit_sensitivity()
            rows=win.channel_rows();self.assertTrue(all(r[3]=="g" and float(r[7])==0.1 for r in rows),rows[0])
            self.assertIn("160 channels",win.note.text())
        finally:win.close()

    def test_filter_dialog_and_layout(self):
        win,server,t,wait=self.dashboard()
        try:
            win.open_filter();d=win.filter_dialog;self.assertTrue(d.isVisible())
            d.kind.setCurrentText("Band-pass");d.f1.setValue(500);d.f2.setValue(4000);d.order.setValue(3);self.assertTrue(d.f2.isEnabled())
            d.apply();self.assertEqual(win.filter_spec,Spec("Band-pass",500,4000,3))
            d.f2.setValue(400);d.apply();self.assertIn("upper",d.status.text());self.assertEqual(win.filter_spec,Spec("Band-pass",500,4000,3))
            d.f2.setValue(4000);d.kind.setCurrentText("Low-pass");d.f1.setValue(.6*win.source_rate());d.apply();self.assertIn("Nyquist",d.status.text())
            with tempfile.TemporaryDirectory() as tmp:
                path=pathlib.Path(tmp)/"layout.json";win.menus.write_layout(path)
                win.set_filter(Spec("Off"));win.menus.read_layout(path);self.assertEqual(win.filter_spec,Spec("Band-pass",500,4000,3))
                win.set_filter(Spec("Low-pass",800,order=2,channels=(0,2)));win.menus.write_layout(path)
                win.set_filter(Spec("Off"));win.menus.read_layout(path);self.assertEqual(win.filter_spec,Spec("Low-pass",800,order=2,channels=(0,2)))
            d.turn_off();self.assertEqual(win.filter_spec.kind,"Off")
        finally:win.close();server.stop();t.join(5)

    def test_channel_list_filter(self):
        from PySide6 import QtCore
        win,server,t,wait=self.dashboard()
        try:
            checked,unchecked=QtCore.Qt.CheckState.Checked,QtCore.Qt.CheckState.Unchecked
            n=win.table.rowCount();self.assertEqual(n,4)
            def shown():return [i for i in range(n) if not win.table.isRowHidden(i)]
            for i in range(n):win.table.item(i,0).setCheckState(checked if i<2 else unchecked)
            self.assertEqual(win.channel_filter.itemText(0),"All channels");self.assertEqual(shown(),[0,1,2,3])
            win.channel_filter.setCurrentIndex(1);self.assertEqual(shown(),[0,1])
            win.channel_filter.setCurrentIndex(2);self.assertEqual(shown(),[2,3])
            win.config.item(2,6).setCheckState(unchecked);win.channel_filter.setCurrentIndex(4);self.assertEqual(shown(),[2])
            win.channel_filter.setCurrentIndex(3);self.assertEqual(shown(),[0,1,3])
            win.config.item(1,2).setText("+Y");win.channel_filter.setCurrentIndex(6);self.assertEqual(shown(),[1])
            win.channel_filter.setCurrentIndex(5);self.assertEqual(shown(),[0,2,3])
            win.channel_filter.setCurrentIndex(8);self.assertEqual(shown(),[0,1,2,3])
            win.units[3]="V";win.filter_channels();self.assertEqual(shown(),[0,1,2])
            win.channel_filter.setCurrentIndex(0);win.search.setText("CH003");self.assertEqual(shown(),[2])
            win.channel_filter.setCurrentIndex(2);self.assertEqual(shown(),[2]);win.channel_filter.setCurrentIndex(1);self.assertEqual(shown(),[])
            # Select all / None act on the channels shown and never touch hidden ones.
            win.channel_filter.setCurrentIndex(0);win.search.setText("")
            for i in range(n):win.table.item(i,0).setCheckState(unchecked)
            win.search.setText("CH00");win.search.setText("CH003");win.set_all(True);self.assertEqual(win.selected(),[2])
            win.search.setText("");self.assertEqual(shown(),[0,1,2,3]);win.set_all(False);self.assertEqual(win.selected(),[])
        finally:win.close();server.stop();t.join(5)


if __name__=="__main__":unittest.main()
