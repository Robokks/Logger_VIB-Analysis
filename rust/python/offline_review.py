"""Recorded waveform analysis and reprocessing workbench; uses read-only source files."""
from PySide6 import QtWidgets,QtCore
import numpy as np
from run_review import RunReview
from offline_sine import sine_result,concat_sine
from offline_random import random_result,products
from offline_transient import transient_result,srs_products
from math_workbench import operate,user_routine
from run_data import export_series
from display_workbench import batch_sine_report
from spectral_review import spectral_statistics,waterfall_data
class OfflineReview(RunReview):
    def __init__(self,owner):
        super().__init__(owner);self.setWindowTitle("Offline analysis / recorded runs")
        self.analysis_tabs=QtWidgets.QTabWidget();self.layout().insertWidget(2,self.analysis_tabs)
        box=QtWidgets.QWidget();form=QtWidgets.QGridLayout(box);self.analysis_tabs.addTab(box,"Swept sine")
        self.ref=QtWidgets.QComboBox();self.ref.setEditable(True);self.ref.addItems([f"CH{i+1:03d}" for i in range(160)])
        self.target=self.number(0,204800,0);self.lp=self.number(0,100000,0);self.lo_s=self.number(1,20000,500);self.hi_s=self.number(2,25000,2000);self.band=self.number(.1,10000,40)
        self.sine_selected=None;self.bandmode=QtWidgets.QComboBox();self.bandmode.addItems(["Fixed Hz","Percent"])
        common=QtWidgets.QHBoxLayout();self.layout().insertLayout(2,common)
        for label,widget in [("Reference",self.ref),("Rate (0=source)",self.target),("LP Hz (0=off)",self.lp)]:common.addWidget(QtWidgets.QLabel(label));common.addWidget(widget)
        controls=[("Min Hz",self.lo_s),("Max Hz",self.hi_s),("Bandwidth",self.band),("Band mode",self.bandmode)]
        for i,(label,widget) in enumerate(controls):form.addWidget(QtWidgets.QLabel(label),0,i);form.addWidget(widget,1,i)
        go=QtWidgets.QPushButton("Analyze / concatenate selected runs");go.clicked.connect(self.sine);form.addWidget(go,2,0,1,4)
        self.processed=[];export=QtWidgets.QPushButton("Export processed data");export.clicked.connect(self.export_processed);form.addWidget(export,2,4,1,3)
        for i,(label,fn) in enumerate([("Select sine channels…",self.select_sine_channels),("Batch sine PDF…",lambda:self.sine_batch(True)),("Batch sine print…",lambda:self.sine_batch(False))]):
            b=QtWidgets.QPushButton(label);b.clicked.connect(fn);form.addWidget(b,3,i*2,1,2)
        random=QtWidgets.QWidget();rf=QtWidgets.QGridLayout(random);self.analysis_tabs.addTab(random,"Random / spectral")
        self.lines=self.number(100,16384,1024);self.lines.setDecimals(0);self.averages=self.number(1,1000,1);self.averages.setDecimals(0);self.overlap=self.number(0,90,0)
        self.random_window=QtWidgets.QComboBox();self.random_window.addItems(["Rectangular","Hann","Blackman","Exponential","Kaiser-Bessel"]);self.random_window.setCurrentIndex(1)
        self.random_avg=QtWidgets.QComboBox();self.random_avg.addItems(["Linear","Exponential","Peak hold"])
        self.octave=QtWidgets.QComboBox();self.octave.addItems(["1","3","6","12","24"])
        for i,(label,widget) in enumerate([("Spectral lines",self.lines),("Averages",self.averages),("Overlap %",self.overlap),("Window",self.random_window),("Average",self.random_avg),("Bands/octave",self.octave)]):rf.addWidget(QtWidgets.QLabel(label),0,i);rf.addWidget(widget,1,i)
        b=QtWidgets.QPushButton("Analyze random");b.clicked.connect(self.random);rf.addWidget(b,2,0,1,2)
        self.rms_low=self.number(0,102400,0);self.rms_high=self.number(1,102400,10000)
        rf.addWidget(QtWidgets.QLabel("RMS band (Hz)"),2,2);rf.addWidget(self.rms_low,2,3);rf.addWidget(self.rms_high,2,4)
        b=QtWidgets.QPushButton("Recorded waterfall");b.clicked.connect(self.waterfall);rf.addWidget(b,3,0,1,3)
        self.rms_readout=QtWidgets.QLabel("Band RMS: —");self.rms_readout.setWordWrap(True);rf.addWidget(self.rms_readout,3,3,1,3)
        shock=QtWidgets.QWidget();sf=QtWidgets.QGridLayout(shock);self.analysis_tabs.addTab(shock,"Transient / SRS")
        self.srs_damp=self.number(1,99,5);self.srs_lo=self.number(1,19999,100);self.srs_hi=self.number(2,20000,10000);self.srs_div=QtWidgets.QComboBox();self.srs_div.addItems(["1","3","6","12","24"]);self.srs_div.setCurrentText("6")
        self.hp=self.number(0,100000,0);self.dc=QtWidgets.QCheckBox("Remove DC");self.trend=QtWidgets.QCheckBox("Remove trend")
        for i,(label,widget) in enumerate([("Damping %",self.srs_damp),("Min Hz",self.srs_lo),("Max Hz",self.srs_hi),("Bands/octave",self.srs_div),("HP Hz",self.hp)]):sf.addWidget(QtWidgets.QLabel(label),0,i);sf.addWidget(widget,1,i)
        sf.addWidget(self.dc,1,5);sf.addWidget(self.trend,1,6);b=QtWidgets.QPushButton("Analyze transient");b.clicked.connect(self.transient);sf.addWidget(b,2,0,1,3)
        self.tolerance=None;b=QtWidgets.QPushButton("Load SRS tolerance CSV");b.clicked.connect(self.load_tolerance);sf.addWidget(b,2,3,1,3)
        mathbox=QtWidgets.QWidget();mf=QtWidgets.QGridLayout(mathbox);self.analysis_tabs.addTab(mathbox,"Math")
        self.math_op=QtWidgets.QComboBox();self.math_op.addItems(["Add","Subtract","Multiply","Divide","Power","Integrate","Differentiate","Sin","Cos","Tan","Asin","Acos","Atan","Sinh","Cosh","Tanh","Asinh","Acosh","Atanh","Abs","Sqrt","Log","Exp","Smooth","Polynomial fit","Remove polynomial trend","Remove spikes","Copy","Append","Extract","Repair","Replace","Low-pass","High-pass","Band-pass","Band-stop"])
        self.math_operand=QtWidgets.QComboBox();self.math_operand.addItems(["Constant","Reference channel"])
        self.math_low=self.number(.01,100000,100);self.math_high=self.number(.01,100000,1000);self.math_imag=self.number(-1e9,1e9,0);self.math_mode=QtWidgets.QComboBox();self.math_mode.addItems(["Recorded waveform","Processed / imported series"]);self.math_a=QtWidgets.QComboBox();self.math_b=QtWidgets.QComboBox();self.math_series=[];self.math_value=self.number(-1e9,1e9,1);self.math_width=self.number(1,10001,5);self.math_degree=self.number(0,8,2);self.math_order=self.number(1,12,4)
        self.math_family=QtWidgets.QComboBox();self.math_family.addItems(["Butterworth","Bessel"]);self.math_start=self.number(0,2000000,0);self.math_count=self.number(0,2000000,100)
        for i,(name,v) in enumerate([("Operation",self.math_op),("Operand",self.math_operand),("Constant/threshold",self.math_value),("Width",self.math_width),("Degree",self.math_degree),("Filter order",self.math_order),("Family",self.math_family),("Start sample",self.math_start),("Count",self.math_count),("Low / HP cutoff Hz",self.math_low),("High / LP cutoff Hz",self.math_high),("Imaginary constant",self.math_imag)]):mf.addWidget(QtWidgets.QLabel(name),2*(i//5),i%5);mf.addWidget(v,2*(i//5)+1,i%5)
        self.derived=None;self.use_derived=QtWidgets.QCheckBox("Use derived signal for offline analysis");mf.addWidget(self.use_derived,8,0,1,2)
        mf.addWidget(self.math_mode,6,0,1,2);mf.addWidget(self.math_a,6,2);mf.addWidget(self.math_b,6,3);b=QtWidgets.QPushButton("Refresh series");b.clicked.connect(self.refresh_series);mf.addWidget(b,6,4);self.math_mode.currentIndexChanged.connect(self.refresh_series);self.analysis_tabs.currentChanged.connect(lambda i:self.refresh_series() if i==3 else None)
        b=QtWidgets.QPushButton("Apply math");b.clicked.connect(self.math_apply);mf.addWidget(b,8,2)
        b=QtWidgets.QPushButton("Run trusted routine…");b.clicked.connect(self.math_routine);mf.addWidget(b,8,3,1,2)
    def math_source(self):
        if len(self.runs)!=1:raise ValueError("Select exactly one recording for math")
        r=self.runs[0];x=self.wave_pair(r,derived=False);return r,x
    def set_derived(self,r,y):
        self.derived=(r.path,r.fs,np.array(y));t=np.arange(len(y))/r.fs;name="Derived "+self.math_op.currentText()
        self.processed.append((name,t,y,r.rows[self.channel.currentText()][3]));self.refresh_series()
        self.add_plot(name,[(name,t,np.abs(y) if np.iscomplexobj(y) else y)]);self.info.setText("Derived data ready; original recording unchanged.")
    def refresh_series(self,*args):
        old=[c.currentIndex() for c in (self.math_a,self.math_b)];self.math_series=list(self.input_series)+list(self.processed)
        for c,i in zip((self.math_a,self.math_b),old):
            c.clear();c.addItems([q[0] for q in self.math_series]);c.setCurrentIndex(min(max(i,0),len(self.math_series)-1))
    def math_options(self):
        op=self.math_op.currentText();lo=self.math_low.value();hi=self.math_high.value()
        return dict(value=complex(self.math_value.value(),self.math_imag.value()) if self.math_imag.value() else self.math_value.value(),width=int(self.math_width.value()),degree=int(self.math_degree.value()),lo=hi if op=="Low-pass" else lo,hi=hi,order=int(self.math_order.value()),family=self.math_family.currentText(),start=int(self.math_start.value()),count=int(self.math_count.value()))
    def math_apply(self):
        try:
            op=self.math_op.currentText();opts=self.math_options()
            if self.math_mode.currentIndex()==1:
                if not self.math_series:raise ValueError("Analyze or import data first")
                name,x,a,unit=self.math_series[self.math_a.currentIndex()];x=np.asarray(x);a=np.asarray(a);b=None
                if op in ("Low-pass","High-pass","Band-pass","Band-stop"):raise ValueError("Time-domain filters require recorded waveform input")
                if self.math_operand.currentIndex()==1:
                    _,bx,b,_=self.math_series[self.math_b.currentIndex()]
                    if op not in ("Append","Replace") and (x.shape!=np.shape(bx) or not np.allclose(x,bx)):raise ValueError("Series must share abscissa")
                uniform=len(x)>1 and x[1]>x[0] and np.allclose(np.diff(x),x[1]-x[0])
                if not uniform and op in ("Integrate","Differentiate","Append"):raise ValueError("Operation requires equally spaced increasing abscissa")
                fs=1/(x[1]-x[0]) if uniform else 1.
                y=operate(a,fs,op,b,**opts);start=opts["start"] if op=="Extract" else 0
                xx=x[start:start+len(y)] if start+len(y)<=len(x) else x[0]+np.arange(len(y))/fs
                label="Derived "+op+" — "+name;self.processed.append((label,xx,y,unit if op in ("Add","Subtract","Copy","Extract","Smooth","Replace","Repair") else ""));self.add_plot(label,[(label,xx,np.abs(y) if np.iscomplexobj(y) else y)]);self.refresh_series();self.info.setText("Processed math complete; complex values preserved.")
            else:
                r,x=self.math_source();a=x[1];b=x[0] if self.math_operand.currentIndex()==1 else None
                y=operate(a,r.fs,op,b,**opts);self.set_derived(r,y)
        except Exception as e:self.fail(e)
    def math_routine(self):
        import shlex
        try:
            r,x=self.math_source();exe,_=QtWidgets.QFileDialog.getOpenFileName(self,"Trusted executable (Python, native adapter, MATLAB or Java wrapper)")
            if not exe:return
            args,ok=QtWidgets.QInputDialog.getText(self,"Arguments","Arguments before input/output NPZ paths")
            if not ok:return
            if QtWidgets.QMessageBox.question(self,"Execute local program","Only execute a trusted program. It runs with your Windows account permissions.")!=QtWidgets.QMessageBox.StandardButton.Yes:return
            self.set_derived(r,user_routine(exe,shlex.split(args,posix=True),x[1],r.fs))
        except Exception as e:self.fail(e)
    def load_tolerance(self):
        p,_=QtWidgets.QFileDialog.getOpenFileName(self,"SRS reference / tolerance (Hz, reference, lower, upper)","","CSV (*.csv)")
        if p:
            try:
                x=np.loadtxt(p,delimiter=",",skiprows=1,ndmin=2)
                if x.shape[1]!=4 or not np.isfinite(x).all() or np.any(np.diff(x[:,0])<=0) or np.any(x[:,2]>x[:,3]):raise ValueError("Expected increasing Hz, reference, lower, upper")
                self.tolerance=x;self.info.setText("Tolerance loaded")
            except Exception as e:self.fail(e)
    def transient(self):
        try:
            if not self.runs:raise ValueError("Select recorded runs")
            for r in self.runs:
                x,y=r.extract(self.channel.currentText(),round(self.start.value()*r.fs),min(2_000_000,max(2,round(self.seconds.value()*r.fs))))
                if self.use_derived.isChecked():
                    if self.derived is None or self.derived[0]!=r.path or np.iscomplexobj(self.derived[2]):raise ValueError("Select real derived signal from this run")
                    y=self.derived[2]
                z=transient_result(y,r.fs,self.srs_damp.value()/100,self.srs_lo.value(),self.srs_hi.value(),int(self.srs_div.currentText()),self.lp.value(),self.hp.value(),self.dc.isChecked(),self.trend.isChecked(),self.owner.dll)
                p=srs_products(z,r.fs);self.processed.extend((r.path.name+" "+k,a,b,u) for k,a,b,u in p)
                self.add_plot(r.path.name+" time",[(p[0][0],p[0][1],p[0][2])]);curves=[(k,a,b) for k,a,b,u in p[1:]]
                if self.tolerance is not None:
                    curves.extend((name,self.tolerance[:,0],self.tolerance[:,i]) for i,name in enumerate(("Reference","Lower tolerance","Upper tolerance"),1))
                self.add_plot(r.path.name+" SRS",curves)
            self.refresh_series();self.info.setText("Offline transient and all SRS components ready")
        except Exception as e:self.fail(e)
    def random(self):
        try:
            if not self.runs:raise ValueError("Select recorded runs")
            band_results=[]
            for r in self.runs:
                z=random_result(self.wave_pair(r),r.fs,int(self.lines.value()),int(self.averages.value()),self.random_avg.currentIndex(),self.overlap.value(),self.random_window.currentIndex(),self.target.value(),self.lp.value(),self.owner.dll)
                p=products(z,1,int(self.octave.currentText()),self.owner.dll)
                hz,rms,minimum,maximum,brms,windows=spectral_statistics(z["wave"][1],z["fs"],2*int(self.lines.value()),self.overlap.value(),self.random_window.currentIndex(),self.rms_low.value(),self.rms_high.value())
                title=self.add_plot(r.path.name+" Frequency-bin RMS / min / max",[("RMS",hz,rms),("Minimum",hz,minimum),("Maximum",hz,maximum)])
                unit=r.rows[self.channel.currentText()][3]
                self.processed.extend((r.path.name+" "+k,hz,v,unit) for k,v in [("Bin RMS",rms),("Bin minimum",minimum),("Bin maximum",maximum)])
                band_results.append(f"{r.path.name} | {self.rms_low.value():g}–{self.rms_high.value():g} Hz RMS = {brms:.7g} {unit} ({windows} windows)")
                self.processed.append((r.path.name+" Band RMS",np.array([(self.rms_low.value()+self.rms_high.value())/2]),np.array([brms]),unit))
                for name,x,y,unit in p:
                    label=r.path.name+" "+name;self.processed.append((label,x,y,unit));self.add_plot(label,[(name,x,np.abs(y) if np.iscomplexobj(y) else y)])
                    if name=="FRF H1":self.add_plot(label+" Nyquist",[("H1",y.real,y.imag)])
            self.rms_readout.setText(" | ".join(band_results));self.rms_readout.setToolTip("\n".join(band_results));self.refresh_series();self.pick.setCurrentText(title);self.info.setText("Random results ready. RMS/min/max use all complete windows, independently of DLL averaging.")
        except Exception as e:self.fail(e)
    def waterfall(self):
        try:
            if not self.runs:raise ValueError("Select recorded runs")
            from offline_sine import prepare_wave
            for r in self.runs:
                start=round(self.start.value()*r.fs);_,y=r.extract(self.channel.currentText(),start,min(2_000_000,max(1,round(self.seconds.value()*r.fs))))
                z,fs=prepare_wave(y[None,:],r.fs,self.target.value(),self.lp.value())
                t,h,a=waterfall_data(z[0],fs,2*int(self.lines.value()),self.overlap.value(),self.random_window.currentIndex(),start/r.fs);self.add_waterfall(r.path.name+" Recorded waterfall (dB re 1 unit²/bin)",t,h,a)
            self.info.setText("Recorded waterfall ready; use Print/PDF selected or all. Up to 256 evenly spaced FFT windows.")
        except Exception as e:self.fail(e)
    def number(self,lo,hi,v):
        n=QtWidgets.QDoubleSpinBox();n.setRange(lo,hi);n.setDecimals(2);n.setValue(v);return n
    def wave_pair(self,r,derived=True):
        start=round(self.start.value()*r.fs);count=min(2_000_000,max(1,round(self.seconds.value()*r.fs)))
        _,ref=r.extract(self.ref.currentText(),start,count);_,out=r.extract(self.channel.currentText(),start,count)
        if derived and self.use_derived.isChecked():
            if self.derived is None or self.derived[0]!=r.path:raise ValueError('Derived data belongs to a different run')
            out=self.derived[2]
            if np.iscomplexobj(out) or len(out)!=len(ref):raise ValueError('Sine/random re-analysis requires real equal-length reference and derived signal')
        return np.stack([ref,out])
    def sine_channels(self):
        ids=sorted({ch for r in self.runs for ch in r.ids})
        return ids if self.all_channels.isChecked() else [ch for ch in (self.sine_selected if self.sine_selected is not None else [self.channel.currentText()]) if ch in ids]
    def select_sine_channels(self):
        ids=sorted({ch for r in self.runs for ch in r.ids})
        if not ids:self.fail("Add recorded runs first");return
        dialog=QtWidgets.QDialog(self);dialog.setWindowTitle("Select recorded sine channels");l=QtWidgets.QVBoxLayout(dialog);items=QtWidgets.QListWidget();l.addWidget(items)
        for ch in ids:
            item=QtWidgets.QListWidgetItem(ch);item.setCheckState(QtCore.Qt.CheckState.Checked if ch in self.sine_channels() else QtCore.Qt.CheckState.Unchecked);items.addItem(item)
        b=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok|QtWidgets.QDialogButtonBox.StandardButton.Cancel);l.addWidget(b);b.accepted.connect(dialog.accept);b.rejected.connect(dialog.reject)
        if dialog.exec():
            self.sine_selected=[items.item(i).text() for i in range(items.count()) if items.item(i).checkState()==QtCore.Qt.CheckState.Checked];self.all_channels.setChecked(False);self.info.setText(f"{len(self.sine_selected)} channels selected for batch sine reports")
    def sine_pages(self):
        ids=self.sine_channels()
        if not ids:raise ValueError("No recorded channels selected")
        for ch in ids:
            results=[]
            for r in self.runs:
                if ch not in r.ids:continue
                start=round(self.start.value()*r.fs);n=min(2_000_000,max(1,round(self.seconds.value()*r.fs)))
                _,ref=r.extract(self.ref.currentText(),start,n);_,out=r.extract(ch,start,n)
                results.append(sine_result(np.stack([ref,out]),r.fs,self.lo_s.value(),self.hi_s.value(),self.band.value(),self.bandmode.currentIndex(),self.target.value(),self.lp.value(),self.owner.dll))
            f,a=concat_sine(results);yield ch+f" — {len(results)} recorded runs",f,a[:,1]
    def sine_batch(self,pdf=True,path=None):
        try:
            if not self.runs or not self.sine_channels():raise ValueError("Select recorded channels first")
            if pdf and not path:
                path,_=QtWidgets.QFileDialog.getSaveFileName(self,"Batch swept sine report","sine-batch.pdf","PDF (*.pdf)")
                if not path:return
            count=batch_sine_report(self.sine_pages(),path,self);self.info.setText(f"Swept sine batch: {count} channel pages");return count
        except Exception as e:self.fail(e);return 0
    def sine(self):
        try:
            results=[sine_result(self.wave_pair(r),r.fs,self.lo_s.value(),self.hi_s.value(),self.band.value(),self.bandmode.currentIndex(),self.target.value(),self.lp.value(),self.owner.dll) for r in self.runs]
            f,a=concat_sine(results);ch=a[:,1]
            self.processed.extend((k,f,ch[k],u) for k,u in [("fundamental_peak",""),("fundamental_rms",""),("broadband_rms",""),("phase_rad","rad"),("transmissibility","ratio")])
            self.add_plot("Tracked response",[(k,f,ch[k]) for k in ("fundamental_rms","broadband_rms")]);self.add_plot("Phase", [("Phase rad",f,ch["phase_rad"])]);self.add_plot("Transmissibility",[("Ratio",f,ch["transmissibility"])])
            self.refresh_series();self.info.setText(f"{len(results)} runs concatenated; {len(f)} valid tracking windows")
        except Exception as e:self.fail(e)
    def export_processed(self):
        p,_=QtWidgets.QFileDialog.getSaveFileName(self,"Processed data","processed.csv","CSV (*.csv);;ASCII (*.txt);;MATLAB (*.mat);;Binary (*.npz);;UFF 58 (*.58);;UFF 58B (*.58b)")
        if p:
            try:export_series(p,self.processed,kind="processed");self.info.setText("Processed data exported")
            except Exception as e:self.fail(e)
