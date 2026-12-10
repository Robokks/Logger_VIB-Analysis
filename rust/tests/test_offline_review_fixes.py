"""Review regressions, using a recorded synthetic source and compiled Windows DLL."""
import os,sys,pathlib,unittest,tempfile
os.environ.setdefault("QT_QPA_PLATFORM","windows")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtWidgets,QtTest,QtCore
from scipy.signal import butter,sosfilt
from dashboard import Dashboard
from offline_review import OfflineReview
from display_workbench import PlotReview,report
from spectral_review import spectral_statistics
from acquisition_part1 import EventCapture,defaults
from wave_tcp import Frame,NO_TRIGGER
from run_data import Run
class OfflineFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.w=Dashboard();self.w.show();self.fs=102400.;t=np.arange(30720)/self.fs
        self.x=np.stack([np.sin(2*np.pi*1000*t),2*np.sin(2*np.pi*1000*t+.3),.5*np.sin(2*np.pi*1000*t-.2)]).astype(np.float32)
        e=EventCapture(defaults(),3,self.fs,self.tmp.name,.3,"Manual",0,0)
        for i in range(6):
            x=self.x[:,i*5120:(i+1)*5120];e.feed(Frame(1,i,i*5120,NO_TRIGGER,self.fs,0,x),x,True)
        self.v=OfflineReview(self.w);self.v.runs=[Run(e.path)];self.v.channel.setCurrentText("CH002");self.v.seconds.setValue(.3);self.v.show();self.app.processEvents()
    def tearDown(self):
        self.v.runs.clear();self.v.close();self.w.close();self.app.processEvents();self.tmp.cleanup()
    def test_sine_srs_validation_messages(self):
        from analysis_modes import validate_sine,validate_srs
        for args,msg in [((0,1000,10,0,102400),"lower frequency"),((100,50,10,0,102400),"upper frequency"),((100,30000,10,0,102400),"sample rate/4"),((100,1000,100,0,102400),"fixed bandwidth"),((100,1000,100,1,102400),"proportional bandwidth")]:
            with self.assertRaisesRegex(ValueError,msg):validate_sine(*args)
        for args,msg in [((0,100,1000,6,102400),"damping"),((.05,0,1000,6,102400),"lower frequency"),((.05,1000,500,6,102400),"upper frequency"),((.05,100,5000,6,10000),"sample rate/5"),((.05,100,1000,2,102400),"octave division"),((.05,100,1000,6,102400,100,200),"lower cutoff")]:
            with self.assertRaisesRegex(ValueError,msg):validate_srs(*args)
    def test_math_cutoff_isolation(self):
        v=self.v;v.math_low.setValue(500);v.math_high.setValue(1500);v.lp.setValue(0);v.hp.setValue(0)
        for op,kind,cut in [("Band-pass","bandpass",[500,1500]),("Band-stop","bandstop",[500,1500]),("High-pass","highpass",500),("Low-pass","lowpass",1500)]:
            v.math_op.setCurrentText(op);v.math_apply()
            np.testing.assert_allclose(v.derived[2],sosfilt(butter(4,cut,btype=kind,fs=self.fs,output="sos"),self.x[1]),rtol=1e-6,atol=1e-8)
        self.assertEqual(v.lp.value(),0);self.assertEqual(v.hp.value(),0)
    def test_band_rms_and_frequency_extrema(self):
        fs=8000;n=800;t=np.arange(n)/fs;y=np.concatenate([np.sin(2*np.pi*1000*t),3*np.sin(2*np.pi*1000*t)])
        h,rms,mi,ma,b,nw=spectral_statistics(y,fs,n,0,0,950,1050)
        k=np.argmax(rms);self.assertEqual(h[k],1000);self.assertAlmostEqual(rms[k],np.sqrt(2.5));self.assertAlmostEqual(mi[k],1/np.sqrt(2));self.assertAlmostEqual(ma[k],3/np.sqrt(2));self.assertAlmostEqual(b,np.sqrt(2.5));self.assertEqual(nw,2)
        self.v.random();self.assertTrue(any("Bin RMS" in q[0] for q in self.v.processed),self.v.info.text());self.assertIn("Hz RMS",self.v.rms_readout.text())
    def test_sine_batch_all_and_selected(self):
        v=self.v;v.all_channels.setChecked(True);self.assertEqual(len(list(v.sine_pages())),3)
        p=pathlib.Path(self.tmp.name)/"all.pdf";self.assertEqual(v.sine_batch(True,p),3,v.info.text());self.assertGreater(p.stat().st_size,1000)
        v.all_channels.setChecked(False);v.sine_selected=["CH002","CH003"];self.assertEqual([q[0].split()[0] for q in v.sine_pages()],["CH002","CH003"])
        self.assertEqual(v.sine_batch(True,p.with_name("selected.pdf")),2,v.info.text())
    def test_cursor(self):
        p=PlotReview(self.w,include_live=False);key=p.add_plot("Cursor",[("A",np.arange(5),np.arange(5)**2)])
        self.assertEqual(p.track_at(key,2.1,4),("A",2.,4.));self.assertIn("Y 4",p.track_readout.text());p.show();QtTest.QTest.qWait(100)
        plot=p.plots[key];scene=plot.plotItem.vb.mapViewToScene(QtCore.QPointF(3,9));pos=plot.mapFromScene(scene);QtTest.QTest.mouseMove(plot.viewport(),pos);QtTest.QTest.qWait(100)
        self.assertIn("Y 9",p.track_readout.text());p.close()
    def test_recorded_waterfall_and_pdf(self):
        v=self.v;v.waterfall();self.assertTrue(v.waterfalls,v.info.text());key=next(iter(v.waterfalls));t,h,z=v.waterfalls[key]
        self.assertAlmostEqual(h[np.argmax(z[0])],1000,delta=50);self.assertEqual(z.shape,(len(t),len(h)))
        self.assertIsNotNone(v.track_at(key,1000,t[0]));p=pathlib.Path(self.tmp.name)/"waterfall.pdf";self.assertTrue(report([(key,v.plots[key])],v.points,p));self.assertGreater(p.stat().st_size,1000)
    def test_offline_excludes_live_and_switches_result(self):
        p=self.w.wave;line=self.w.wave_line;self.w.graphs.data(p,line,np.arange(5),np.arange(5),"CH001","Live")
        self.w.nav.setCurrentIndex(0);self.app.processEvents()
        live=PlotReview(self.w);self.assertTrue(live.plots);live.close()
        v=OfflineReview(self.w);self.assertFalse(v.plots);v.runs=list(self.v.runs);v.channel.setCurrentText("CH002");v.seconds.setValue(.3);v.sine()
        self.assertTrue(v.plots,v.info.text());self.assertIn(v.pick.currentText(),v.plots);self.assertEqual(v.tabs.currentWidget(),v.plots[v.pick.currentText()]);v.runs.clear();v.close()
    def test_processed_complex(self):
        v=self.v;x=np.arange(4.);a=np.array([1+2j,2+3j,3+4j,4+5j]);v.processed=[("H1",x,a,""),("CSD",x,a*2,"")];v.refresh_series();v.math_mode.setCurrentIndex(1);v.math_op.setCurrentText("Multiply");v.math_value.setValue(2);v.math_imag.setValue(1);v.math_apply()
        np.testing.assert_allclose(v.processed[-1][2],a*(2+1j));v.math_a.setCurrentIndex(0);v.math_b.setCurrentIndex(1);v.math_operand.setCurrentIndex(1);v.math_op.setCurrentText("Add");v.math_apply();np.testing.assert_allclose(v.processed[-1][2],3*a);np.testing.assert_array_equal(v.processed[0][2],a)
if __name__=="__main__":unittest.main(verbosity=2)
