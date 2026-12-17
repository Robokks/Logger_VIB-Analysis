"""Datalog statistics log: RMS, min, max, peak per channel and interval with timestamp and elapsed seconds."""
import csv,datetime,json,os,pathlib,sys,tempfile,threading,time,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from acquisition_part1 import EventCapture,defaults
from wave_tcp import Frame,NO_TRIGGER

FS=100.


def frame(first,x):
    return Frame(1,first//x.shape[1],first,NO_TRIGGER,FS,0,x)


def read(path):
    with open(path,newline="",encoding="utf-8") as f:return list(csv.DictReader(f))


def signal(n=60):
    t=np.arange(n)
    return np.array([np.linspace(-2,5,n),3*np.sin(2*np.pi*t/20)+1,np.full(n,.5)],dtype=np.float32)


class TestStatsLog(unittest.TestCase):
    def capture(self,tmp,**kw):
        rows=defaults();rows[0][1]="Engine X";rows[0][3]="g";rows[1][3]="m/s²";rows[2][6]="0"   # CH003 not recorded
        kw.setdefault("name","");return EventCapture(rows,3,FS,tmp,kw.pop("seconds",.6),"Manual",0,0,**kw)

    def test_values_system_time_and_seconds(self):
        from scipy import stats
        x=signal(60);before=datetime.datetime.now(datetime.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            e=self.capture(tmp,stats_interval=.2)            # 20 samples per interval, blocks of 15 straddle the intervals
            for k in range(4):e.feed(frame(k*15,x[:,k*15:(k+1)*15]),x[:,k*15:(k+1)*15],manual=(k==0))
            after=datetime.datetime.now(datetime.timezone.utc)
            self.assertEqual(e.state,"COMPLETE");rows=read(e.path/"statistics.csv")
            self.assertEqual(list(rows[0]),["start_timestamp_local","start_timestamp_utc","start_s","end_s","channel","name","unit","rms","min","max","peak",
                                            "mean","std","peak_to_peak","crest_factor","skewness","kurtosis","samples"])
            self.assertEqual(len(rows),6)                          # 3 intervals x 2 recorded channels
            self.assertEqual([r["channel"] for r in rows[:2]],["CH001","CH002"]);self.assertEqual((rows[0]["name"],rows[0]["unit"],rows[1]["unit"]),("Engine X","g","m/s²"))
            for i,r in enumerate(rows):
                ch,block=i%2,i//2;seg=x[ch,block*20:(block+1)*20].astype(float)
                self.assertAlmostEqual(float(r["rms"]),float(np.sqrt(np.mean(seg**2))),places=6)
                self.assertAlmostEqual(float(r["min"]),seg.min(),places=6);self.assertAlmostEqual(float(r["max"]),seg.max(),places=6)
                self.assertAlmostEqual(float(r["peak"]),np.abs(seg).max(),places=6);self.assertEqual(r["samples"],"20")
                self.assertAlmostEqual(float(r["mean"]),seg.mean(),places=6);self.assertAlmostEqual(float(r["std"]),seg.std(),places=6)
                self.assertAlmostEqual(float(r["peak_to_peak"]),seg.max()-seg.min(),places=6)
                self.assertAlmostEqual(float(r["crest_factor"]),np.abs(seg).max()/np.sqrt(np.mean(seg**2)),places=6)
                self.assertAlmostEqual(float(r["skewness"]),float(stats.skew(seg)),places=5)
                self.assertAlmostEqual(float(r["kurtosis"]),float(stats.kurtosis(seg,fisher=False)),places=5)
                self.assertAlmostEqual(float(r["start_s"]),.2*block,places=3);self.assertAlmostEqual(float(r["end_s"]),.2*(block+1),places=3)
            # the first row is the moment logging started (system time) at 0 s; later rows are PC clock times in order
            meta=json.loads((e.path/"event.json").read_text());start=datetime.datetime.fromisoformat(meta["start_datetime_utc"])
            first=datetime.datetime.fromisoformat(rows[0]["start_timestamp_utc"]);self.assertAlmostEqual((first-start).total_seconds(),0,delta=.002);self.assertEqual(rows[0]["start_s"],"0.000")
            stamps=[datetime.datetime.fromisoformat(r["start_timestamp_utc"]) for r in rows[::2]]
            self.assertEqual(stamps,sorted(stamps));self.assertTrue(all(before-datetime.timedelta(seconds=1)<=t<=after+datetime.timedelta(seconds=1) for t in stamps))
            for r in rows:self.assertIsNotNone(datetime.datetime.fromisoformat(r["start_timestamp_local"]).utcoffset())
            self.assertEqual(meta["statistics"],{"file":"statistics.csv","interval_s":.2,"unit":"channel engineering unit"})

    def test_moments_are_exact_with_a_large_dc_offset(self):
        from scipy import stats
        rng=np.random.RandomState(3);noise=rng.randn(2,200)
        x=np.vstack([noise[0]*.01+9.5,(noise[1]**3)*.02+9.5]).astype(np.float32)        # IEPE-style bias, small AC part
        with tempfile.TemporaryDirectory() as tmp:
            e=self.capture(tmp,stats_interval=1.,seconds=2)
            for k in range(0,200,35):
                part=x[:,k:k+35]; e.feed(frame(k,part),part,manual=(k==0))
            rows=read(e.path/"statistics.csv");self.assertEqual(len(rows),4)             # 2 intervals of 100 samples, 2 channels
            for i,r in enumerate(rows):
                seg=x[i%2,(i//2)*100:(i//2+1)*100].astype(float)
                self.assertAlmostEqual(float(r["std"]),seg.std(),places=7);self.assertAlmostEqual(float(r["skewness"]),float(stats.skew(seg)),places=4)
                self.assertAlmostEqual(float(r["kurtosis"]),float(stats.kurtosis(seg,fisher=False)),places=4)

    def test_constant_signal_leaves_undefined_statistics_empty(self):
        rows_cfg=defaults();rows_cfg[2][6]="1"
        x=np.vstack([signal(60)[:2],np.full((1,60),.5,np.float32)])
        with tempfile.TemporaryDirectory() as tmp:
            e=EventCapture(rows_cfg,3,FS,tmp,.6,"Manual",0,0,stats_interval=.6);e.feed(frame(0,x),x,manual=True)
            const=read(e.path/"statistics.csv")[2]
            self.assertEqual((const["channel"],const["std"],const["peak_to_peak"],const["crest_factor"]),("CH003","0","0","1"));self.assertEqual((const["skewness"],const["kurtosis"]),("",""))

    def test_partial_last_interval_is_written(self):
        x=signal(60)
        with tempfile.TemporaryDirectory() as tmp:
            e=self.capture(tmp,stats_interval=1.,seconds=5);e.feed(frame(0,x[:,:25]),x[:,:25],manual=True);e.cancel()
            self.assertEqual(e.state,"INCOMPLETE");rows=read(e.path/"statistics.csv");self.assertEqual(len(rows),2)
            self.assertEqual((rows[0]["samples"],rows[0]["start_s"],rows[0]["end_s"]),("25","0.000","0.250"));self.assertAlmostEqual(float(rows[1]["max"]),float(x[1,:25].max()),places=5)

    def test_one_block_spanning_several_intervals(self):
        x=signal(60)
        with tempfile.TemporaryDirectory() as tmp:
            e=self.capture(tmp,stats_interval=.1)
            e.feed(frame(0,x[:,:35]),x[:,:35],manual=True);e.feed(frame(35,x[:,35:]),x[:,35:])
            rows=read(e.path/"statistics.csv");self.assertEqual(len(rows),12)                  # 6 intervals of 10 samples, 2 channels
            self.assertEqual([r["samples"] for r in rows[::2]],["10"]*6);self.assertAlmostEqual(float(rows[-1]["end_s"]),.6,places=3);self.assertAlmostEqual(float(rows[-1]["start_s"]),.5,places=3)

    def test_named_recording_and_disabled(self):
        x=signal(60)
        with tempfile.TemporaryDirectory() as tmp:
            e=self.capture(tmp,name="Bench A",stats_interval=.3);e.feed(frame(0,x),x,manual=True)
            self.assertTrue((e.path/"Bench A_stats.csv").is_file());self.assertEqual(json.loads((e.path/"event.json").read_text())["statistics"]["file"],"Bench A_stats.csv")
            e=self.capture(tmp,name="Off",stats_interval=0);e.feed(frame(0,x),x,manual=True)
            self.assertEqual([p.name for p in e.path.iterdir() if "stat" in p.name],[]);self.assertIsNone(json.loads((e.path/"event.json").read_text())["statistics"])

    def test_invalid_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad in (-1,.001,5000,float("nan")):
                with self.subTest(bad=bad),self.assertRaises(ValueError):self.capture(tmp,stats_interval=bad)
            self.assertEqual(list(pathlib.Path(tmp).iterdir()),[])

    def test_waveform_recording_unaffected(self):
        from run_data import Run
        x=signal(60)
        with tempfile.TemporaryDirectory() as tmp:
            e=self.capture(tmp,stats_interval=.2,storage="TDMS engineering");e.feed(frame(0,x),x,manual=True)
            with Run(e.path) as r:self.assertEqual(r.count,60);np.testing.assert_allclose(r.extract("CH002")[1],x[1],rtol=1e-6)


class TestStatsGui(unittest.TestCase):
    def test_datalog_writes_statistics(self):
        from PySide6 import QtTest,QtWidgets
        from dashboard import Dashboard
        from wave_tcp import Server
        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        server=Server(port=0,channels=4,signal_mode="Broadband random");t=threading.Thread(target=server.serve,daemon=True);t.start();w=Dashboard();w.show()
        def wait(done,seconds=20):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                QtTest.QTest.qWait(50)
                if done():return True
            return False
        try:
            self.assertTrue(server.ready.wait(10))
            with tempfile.TemporaryDirectory() as tmp:
                w.event_folder.setText(tmp);w.event_storage.setCurrentText("TDMS engineering");w.port.setValue(server.port)
                self.assertTrue(w.stats_on.isChecked());self.assertEqual(w.stats_interval.value(),1.0);w.stats_interval.setValue(.2)
                w.connect_btn.click();self.assertTrue(wait(lambda:w.frame is not None),w.note.text());self.assertTrue(wait(lambda:w.log_start.isVisibleTo(w)))
                w.log_name.setText("StatsRun");w.log_start.click();self.assertTrue(wait(lambda:w.worker.capture_status[0]=="CAPTURING",10),str(w.worker.capture_status))
                wait(lambda:False,1.6);self.assertFalse(w.stats_interval.isEnabled())
                w.stop_datalog();self.assertTrue(wait(lambda:w.worker.capture_status[0] not in ("CAPTURING","ARMED"),10))
                rows=read(pathlib.Path(tmp)/"StatsRun"/"StatsRun_stats.csv")
                self.assertGreaterEqual(len(rows),8);self.assertEqual(len(rows)%4,0,"every interval lists all 4 channels")
                elapsed=[float(r["start_s"]) for r in rows[::4]];self.assertEqual(elapsed[0],0.0);self.assertEqual(elapsed,sorted(elapsed));self.assertGreater(float(rows[-1]["end_s"]),.6);self.assertEqual(len(set(elapsed)),len(elapsed))
                self.assertTrue(all(float(r["rms"])>0 and float(r["peak"])>=float(r["max"])-1e-9 for r in rows))
        finally:
            w.close();server.stop();t.join(5)


if __name__=="__main__":unittest.main()
