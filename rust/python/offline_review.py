"""Recorded waveform analysis and reprocessing workbench; uses read-only source files."""
from PySide6 import QtWidgets
import numpy as np
from run_review import RunReview
from offline_sine import sine_result,concat_sine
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
