"""Recorded waveform analysis and reprocessing workbench; uses read-only source files."""
from PySide6 import QtWidgets
import numpy as np
from run_review import RunReview
from offline_sine import sine_result,concat_sine
from offline_random import random_result,products
from run_data import export_series
class OfflineReview(RunReview):
    def __init__(self,owner):
        super().__init__(owner);self.setWindowTitle("Offline analysis / recorded runs")
        box=QtWidgets.QGroupBox("Swept sine re-analysis");form=QtWidgets.QGridLayout(box);self.layout().insertWidget(2,box)
        self.ref=QtWidgets.QComboBox();self.ref.setEditable(True);self.ref.addItems([f"CH{i+1:03d}" for i in range(160)])
        self.target=self.number(0,204800,0);self.lp=self.number(0,100000,0);self.lo_s=self.number(1,20000,500);self.hi_s=self.number(2,25000,2000);self.band=self.number(.1,10000,40)
        self.bandmode=QtWidgets.QComboBox();self.bandmode.addItems(["Fixed Hz","Percent"])
        controls=[("Reference",self.ref),("Rate (0=source)",self.target),("LP Hz (0=off)",self.lp),("Min Hz",self.lo_s),("Max Hz",self.hi_s),("Bandwidth",self.band),("Band mode",self.bandmode)]
        for i,(label,widget) in enumerate(controls):form.addWidget(QtWidgets.QLabel(label),0,i);form.addWidget(widget,1,i)
        go=QtWidgets.QPushButton("Analyze / concatenate selected runs");go.clicked.connect(self.sine);form.addWidget(go,2,0,1,4)
        self.processed=[];export=QtWidgets.QPushButton("Export processed data");export.clicked.connect(self.export_processed);form.addWidget(export,2,4,1,3)
        random=QtWidgets.QGroupBox("Random / spectral re-analysis");rf=QtWidgets.QGridLayout(random);self.layout().insertWidget(3,random)
        self.lines=self.number(100,16384,1024);self.lines.setDecimals(0);self.averages=self.number(1,1000,1);self.averages.setDecimals(0);self.overlap=self.number(0,90,0)
        self.random_window=QtWidgets.QComboBox();self.random_window.addItems(["Rectangular","Hann","Blackman","Exponential","Kaiser-Bessel"]);self.random_window.setCurrentIndex(1)
        self.random_avg=QtWidgets.QComboBox();self.random_avg.addItems(["Linear","Exponential","Peak hold"])
        self.octave=QtWidgets.QComboBox();self.octave.addItems(["1","3","6","12","24"])
        for i,(label,widget) in enumerate([("Spectral lines",self.lines),("Averages",self.averages),("Overlap %",self.overlap),("Window",self.random_window),("Average",self.random_avg),("Bands/octave",self.octave)]):rf.addWidget(QtWidgets.QLabel(label),0,i);rf.addWidget(widget,1,i)
        b=QtWidgets.QPushButton("Analyze random");b.clicked.connect(self.random);rf.addWidget(b,2,0,1,3)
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
            self.info.setText("Random results ready. Peak hold does not produce reference cross estimates.")
        except Exception as e:self.fail(e)
    def number(self,lo,hi,v):
        n=QtWidgets.QDoubleSpinBox();n.setRange(lo,hi);n.setDecimals(2);n.setValue(v);return n
    def wave_pair(self,r):
        start=round(self.start.value()*r.fs);count=min(2_000_000,max(1,round(self.seconds.value()*r.fs)))
        _,ref=r.extract(self.ref.currentText(),start,count);_,out=r.extract(self.channel.currentText(),start,count)
        return np.stack([ref,out])
    def sine(self):
        try:
            results=[sine_result(self.wave_pair(r),r.fs,self.lo_s.value(),self.hi_s.value(),self.band.value(),self.bandmode.currentIndex(),self.target.value(),self.lp.value(),self.owner.dll) for r in self.runs]
            f,a=concat_sine(results);ch=a[:,1]
            self.processed=[(k,f,ch[k],u) for k,u in [("fundamental_peak",""),("fundamental_rms",""),("broadband_rms",""),("phase_rad","rad"),("transmissibility","ratio")]]
            self.add_plot("Tracked response",[(k,f,ch[k]) for k in ("fundamental_rms","broadband_rms")]);self.add_plot("Phase", [("Phase rad",f,ch["phase_rad"])]);self.add_plot("Transmissibility",[("Ratio",f,ch["transmissibility"])])
            self.info.setText(f"{len(results)} runs concatenated; {len(f)} valid tracking windows")
        except Exception as e:self.fail(e)
    def export_processed(self):
        p,_=QtWidgets.QFileDialog.getSaveFileName(self,"Processed data","processed.csv","CSV (*.csv);;ASCII (*.txt);;MATLAB (*.mat);;Binary (*.npz);;UFF 58 (*.58);;UFF 58B (*.58b)")
        if p:
            try:export_series(p,self.processed,kind="processed");self.info.setText("Processed data exported")
            except Exception as e:self.fail(e)
