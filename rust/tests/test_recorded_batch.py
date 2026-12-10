"""Recorded batch report regression: native DLL, real recorded data and Qt PDF."""
import os,sys,pathlib,tempfile,unittest
os.environ.setdefault("QT_QPA_PLATFORM","windows")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtWidgets,QtCore,QtPdf
from unittest.mock import patch
from acquisition_part1 import EventCapture,defaults
from wave_tcp import Frame,NO_TRIGGER
from run_data import Run
from dashboard import Dashboard
from offline_review import OfflineReview
from recorded_batch import RecordedBatchDialog,Settings,report_rows,bounds,write_report
from vibration import load_dll
def load_pdf(path):
    # Never pass a disk path to QtPdf on Windows: its native backend may retain the file handle after close.
    buf=QtCore.QBuffer();buf.setData(QtCore.QByteArray(path.read_bytes()));buf.open(QtCore.QIODevice.OpenModeFlag.ReadOnly)
    doc=QtPdf.QPdfDocument();doc.load(buf);return doc,buf
class RecordedBatch(unittest.TestCase):
    def test_full_run_selection_and_warning(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        from run_review import RunReview
        from types import SimpleNamespace
        run=SimpleNamespace(count=6_144_001,fs=102400.)
        run.selection=lambda *args,**kw:Run.selection(run,*args,**kw)
        w=Dashboard();v=RunReview(w);off=OfflineReview(w)
        try:
            for dialog in (v,off):
                dialog.seconds.setValue(60);self.assertEqual(dialog.seconds.value(),60)
                self.assertEqual(dialog.selected_range(run),(0,6_144_000))
                dialog.start.setValue(5);dialog.entire_run.setChecked(True)
                self.assertFalse(dialog.seconds.isEnabled());self.assertFalse(dialog.start.isEnabled());self.assertEqual(dialog.selected_range(run),(0,6_144_001))
                with self.assertRaisesRegex(ValueError,"memory limit"):dialog.selected_range(run,2)
                dialog.entire_run.setChecked(False);self.assertTrue(dialog.seconds.isEnabled())
                dialog.seconds.setValue(600);self.assertEqual(dialog.seconds.value(),600)
                with self.assertRaisesRegex(ValueError,"exceeds available"):dialog.selected_range(run)
        finally:v.close();off.close();w.close()
    def test_review_closes_persistent_reader(self):
        from run_review import RunReview
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            e=EventCapture(defaults(),1,1000,tmp,.1,"Manual",0,0,storage="TDMS engineering")
            x=np.arange(100,dtype=np.float32)[None,:]
            e.feed(Frame(1,0,0,NO_TRIGGER,1000.,0,x),x,True)
            w=Dashboard()
            try:
                for cls,action in ((RunReview,lambda dlg:dlg.close()),(OfflineReview,lambda dlg:dlg.reject()),(OfflineReview,lambda dlg:w.close())):
                    dlg=cls(w);run=Run(e.path);dlg.runs.append(run);dlg.show();app.processEvents()
                    action(dlg);app.processEvents()
                    self.assertTrue(run.closed);self.assertIsNone(run._tdms_reader);self.assertEqual(dlg.runs,[])
                    with self.assertRaisesRegex(ValueError,"closed"):run.extract("CH001",0,10)
                    src=e.path/"waveform.tdms";dest=e.path/"renamed.tdms";src.rename(dest);dest.rename(src)
                    run.close();dlg.close()
            finally:w.close()
    def test_whole_run_burst_and_persistent_tdms(self):
        from nptdms import TdmsFile
        from datetime import datetime
        fs=102400.;count=30*int(fs)
        with tempfile.TemporaryDirectory() as tmp:
            e=EventCapture(defaults(),1,fs,tmp,30,"Manual",0,0,storage="TDMS engineering")
            # 10 s burst in the middle, absent in the last FFT window.
            for i,start in enumerate(range(0,count,51200)):
                time=(start+np.arange(min(51200,count-start)))/fs
                y=(np.sin(2*np.pi*1000*time)+2*np.sin(2*np.pi*3000*time)*((time>=10)&(time<20))).astype(np.float32)[None,:]
                e.feed(Frame(1,i,start,NO_TRIGGER,fs,0,y),y,True)
            self.assertEqual(e.state,"COMPLETE")
            import json
            meta=json.loads((e.path/"event.json").read_text())
            self.assertIsNotNone(datetime.fromisoformat(meta["start_datetime_utc"]).tzinfo)
            self.assertIsNotNone(datetime.fromisoformat(meta["start_datetime_local"]).tzinfo)
            with patch.object(TdmsFile,"open",wraps=TdmsFile.open) as opened:
                run=Run(e.path)
                try:
                    s=Settings(seconds=30,lines=512,averages=1,window=0,fmax=4000,amin=.8,entire=True)
                    row=next(report_rows(run,["CH001"],s,load_dll()))
                    self.assertEqual(row["count"],count);self.assertEqual(row["segments"],3000)
                    for f,amp in ((1000,1),(3000,2)):
                        k=np.argmin(abs(row["f"]-f));self.assertAlmostEqual(row["amplitude"][k],amp,places=5)
                        self.assertTrue(any(abs(p-f)<1 for p,a in row["peaks"]))
                    self.assertLess(row["averaged_amplitude"][30],.01)
                    self.assertEqual(run.selection(0,30),(0,count))
                    x,y=run.extract_range("CH001",0,count);self.assertEqual(len(y),count);self.assertAlmostEqual(x[-1],(count-1)/fs)
                    self.assertEqual(opened.call_count,1,"TDMS metadata must not be re-read per block")
                    with self.assertRaisesRegex(ValueError,"memory limit"):run.selection(0,30,128)
                    with self.assertRaisesRegex(ValueError,"exceeds available"):run.selection(1,30)
                finally:run.close()
            (e.path/"waveform.tdms").rename(e.path/"closed.tdms")

    def test_recorded_batch_all_subset_peaks_pdf(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        w=Dashboard();v=OfflineReview(w);fs=102400.;t=np.arange(10240)/fs
        x=np.stack([np.sin(2*np.pi*1000*t)+.25*np.sin(2*np.pi*2000*t),2*np.sin(2*np.pi*1000*t)+.5*np.sin(2*np.pi*3000*t),3*np.sin(2*np.pi*1000*t)]).astype(np.float32)
        with tempfile.TemporaryDirectory() as tmp:
            rows=defaults();rows[1][4]="2"
            e=EventCapture(rows,3,fs,tmp,.1,"Manual",0,0)
            for i in range(2):
                q=x[:,i*5120:(i+1)*5120];e.feed(Frame(1,i,i*5120,NO_TRIGGER,fs,0,q),q,True)
            run=Run(e.path);v.runs=[run];v.channel.setCurrentText("CH002");v.seconds.setValue(.1);v.all_channels.setChecked(True)
            dlg=RecordedBatchDialog(v);dlg.show();app.processEvents()
            dlg.lines.setValue(512);dlg.window.setCurrentIndex(0);dlg.fmin.setValue(900);dlg.fmax.setValue(1100);dlg.amin.setValue(.8);dlg.amax.setValue(3.5)
            self.assertEqual(dlg.selected(),["CH001","CH002","CH003"])
            lib=load_dll(w.dll);out=list(report_rows(run,dlg.selected(),dlg.settings(),lib))
            self.assertEqual([len(a["peaks"]) for a in out],[1,0,1]);self.assertAlmostEqual(out[0]["peaks"][0][0],1000);self.assertAlmostEqual(out[2]["peaks"][0][1],3,places=5)
            self.assertAlmostEqual(np.max(out[1]["y"]),float(np.max(x[1])*2),places=5)
            self.assertEqual(len(out[0]["f"]),513)
            self.assertEqual(out[0]["count"],10240)
            self.assertFalse(v.plots);self.assertIsNone(w.displayed)
            for name,ids in [("all",["CH001","CH002","CH003"]),("subset",["CH001","CH003"])]:
                dlg.select_all(False)
                for i in range(dlg.list.count()):
                    if dlg.list.item(i).data(QtCore.Qt.ItemDataRole.UserRole) in ids:dlg.list.item(i).setCheckState(QtCore.Qt.CheckState.Checked)
                self.assertEqual(dlg.selected(),ids)
                path=pathlib.Path(tmp)/(name+".pdf")
                with patch.object(QtWidgets.QFileDialog,"getSaveFileName",return_value=(str(path),"PDF")):dlg.pdf.click()
                self.assertIn(f"{len(ids)} recorded channels",dlg.note.text(),dlg.note.text())
                self.assertGreater(path.stat().st_size,1000)
                doc,buf=load_pdf(path);self.assertEqual(doc.error(),QtPdf.QPdfDocument.Error.None_);self.assertEqual(doc.pageCount(),len(ids))
                for i,ch in enumerate(ids):
                    content=doc.getAllText(i).text();self.assertIn(ch,content);self.assertIn("qualifying FFT peaks",content)
                doc.close();del doc;buf.close();path.unlink()
            # More peaks than fit on the first page: ensure the remainder is printed.
            many=dict(out[0]);many["peaks"]=[(900+j*5,1.) for j in range(25)]
            extra=pathlib.Path(tmp)/"continued.pdf";self.assertEqual(write_report(iter([many]),extra),(1,2))
            doc,buf=load_pdf(extra);self.assertEqual(doc.error(),QtPdf.QPdfDocument.Error.None_);self.assertEqual(doc.pageCount(),2);self.assertIn("Peak list continued",doc.getAllText(1).text());doc.close();del doc;buf.close();extra.unlink()
            dlg.whole.setChecked(True);self.assertEqual(bounds(run,dlg.settings()),(0,10240))
            whole=next(report_rows(run,["CH003"],dlg.settings(),lib));self.assertEqual(whole["count"],run.count);self.assertEqual(whole["peaks"],out[2]["peaks"])
            dlg.select_all(False);self.assertFalse(dlg.pdf.isEnabled());self.assertFalse(dlg.print.isEnabled())
            with self.assertRaises(ValueError):bounds(run,Settings(seconds=.1,fmax=999999))
            dlg.close();v.close();run.close();w.close();app.processEvents()
if __name__=="__main__":unittest.main(verbosity=2)
