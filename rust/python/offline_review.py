"""Recorded waveform analysis and reprocessing workbench; uses read-only source files."""
from PySide6 import QtWidgets
import numpy as np
from run_review import RunReview
from offline_sine import sine_result,concat_sine
from offline_random import random_result,products
from offline_transient import transient_result,srs_products
from math_workbench import operate,user_routine
from run_data import export_series
class OfflineReview(RunReview):
    def __init__(self,owner):
        super().__init__(owner);self.setWindowTitle("Offline analysis / recorded runs")
        self.analysis_tabs=QtWidgets.QTabWidget();self.layout().insertWidget(2,self.analysis_tabs)
        box=QtWidgets.QWidget();form=QtWidgets.QGridLayout(box);self.analysis_tabs.addTab(box,"Swept sine")
        self.ref=QtWidgets.QComboBox();self.ref.setEditable(True);self.ref.addItems([f"CH{i+1:03d}" for i in range(160)])
        self.target=self.number(0,204800,0);self.lp=self.number(0,100000,0);self.lo_s=self.number(1,20000,500);self.hi_s=self.number(2,25000,2000);self.band=self.number(.1,10000,40)
        self.bandmode=QtWidgets.QComboBox();self.bandmode.addItems(["Fixed Hz","Percent"])
        common=QtWidgets.QHBoxLayout();self.layout().insertLayout(2,common)
        for label,widget in [("Reference",self.ref),("Rate (0=source)",self.target),("LP Hz (0=off)",self.lp)]:common.addWidget(QtWidgets.QLabel(label));common.addWidget(widget)
        controls=[("Min Hz",self.lo_s),("Max Hz",self.hi_s),("Bandwidth",self.band),("Band mode",self.bandmode)]
        for i,(label,widget) in enumerate(controls):form.addWidget(QtWidgets.QLabel(label),0,i);form.addWidget(widget,1,i)
        go=QtWidgets.QPushButton("Analyze / concatenate selected runs");go.clicked.connect(self.sine);form.addWidget(go,2,0,1,4)
        self.processed=[];export=QtWidgets.QPushButton("Export processed data");export.clicked.connect(self.export_processed);form.addWidget(export,2,4,1,3)
        random=QtWidgets.QWidget();rf=QtWidgets.QGridLayout(random);self.analysis_tabs.addTab(random,"Random / spectral")
        self.lines=self.number(100,16384,1024);self.lines.setDecimals(0);self.averages=self.number(1,1000,1);self.averages.setDecimals(0);self.overlap=self.number(0,90,0)
        self.random_window=QtWidgets.QComboBox();self.random_window.addItems(["Rectangular","Hann","Blackman","Exponential","Kaiser-Bessel"]);self.random_window.setCurrentIndex(1)
        self.random_avg=QtWidgets.QComboBox();self.random_avg.addItems(["Linear","Exponential","Peak hold"])
        self.octave=QtWidgets.QComboBox();self.octave.addItems(["1","3","6","12","24"])
        for i,(label,widget) in enumerate([("Spectral lines",self.lines),("Averages",self.averages),("Overlap %",self.overlap),("Window",self.random_window),("Average",self.random_avg),("Bands/octave",self.octave)]):rf.addWidget(QtWidgets.QLabel(label),0,i);rf.addWidget(widget,1,i)
        b=QtWidgets.QPushButton("Analyze random");b.clicked.connect(self.random);rf.addWidget(b,2,0,1,3)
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
            self.processed=[]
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
            self.processed=[]
            for r in self.runs:
                z=random_result(self.wave_pair(r),r.fs,int(self.lines.value()),int(self.averages.value()),self.random_avg.currentIndex(),self.overlap.value(),self.random_window.currentIndex(),self.target.value(),self.lp.value(),self.owner.dll)
                p=products(z,1,int(self.octave.currentText()),self.owner.dll)
                for name,x,y,unit in p:
                    label=r.path.name+" "+name;self.processed.append((label,x,y,unit));self.add_plot(label,[(name,x,np.abs(y) if np.iscomplexobj(y) else y)])
                    if name=="FRF H1":self.add_plot(label+" Nyquist",[("H1",y.real,y.imag)])
            self.refresh_series();self.info.setText("Random results ready. Peak hold does not produce reference cross estimates.")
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
    def sine(self):
        try:
            results=[sine_result(self.wave_pair(r),r.fs,self.lo_s.value(),self.hi_s.value(),self.band.value(),self.bandmode.currentIndex(),self.target.value(),self.lp.value(),self.owner.dll) for r in self.runs]
            f,a=concat_sine(results);ch=a[:,1]
            self.processed=[(k,f,ch[k],u) for k,u in [("fundamental_peak",""),("fundamental_rms",""),("broadband_rms",""),("phase_rad","rad"),("transmissibility","ratio")]]
            self.add_plot("Tracked response",[(k,f,ch[k]) for k in ("fundamental_rms","broadband_rms")]);self.add_plot("Phase", [("Phase rad",f,ch["phase_rad"])]);self.add_plot("Transmissibility",[("Ratio",f,ch["transmissibility"])])
            self.refresh_series();self.info.setText(f"{len(results)} runs concatenated; {len(f)} valid tracking windows")
        except Exception as e:self.fail(e)
    def export_processed(self):
        p,_=QtWidgets.QFileDialog.getSaveFileName(self,"Processed data","processed.csv","CSV (*.csv);;ASCII (*.txt);;MATLAB (*.mat);;Binary (*.npz);;UFF 58 (*.58);;UFF 58B (*.58b)")
        if p:
            try:export_series(p,self.processed,kind="processed");self.info.setText("Processed data exported")
            except Exception as e:self.fail(e)
