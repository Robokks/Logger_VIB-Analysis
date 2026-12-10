"""Recorded run selection, compare, export/import, and reference checks."""
from PySide6 import QtCore,QtWidgets
import numpy as np
from display_workbench import PlotReview
from run_data import Run,export_series,import_uff,calibrate_row
class RunReview(PlotReview):
    def __init__(self,owner):
        super().__init__(owner,include_live=False);self.setWindowTitle("Recorded data / run comparison");self.runs=[];self.input_series=[]
        bar=QtWidgets.QHBoxLayout();self.layout().insertLayout(0,bar)
        self.channel=QtWidgets.QComboBox();self.channel.setEditable(True);self.channel.addItems([f"CH{i+1:03d}" for i in range(160)])
        self.start=QtWidgets.QDoubleSpinBox();self.start.setDecimals(6);self.start.setRange(0,1e12);self.seconds=QtWidgets.QDoubleSpinBox();self.seconds.setDecimals(6);self.seconds.setRange(.000001,1e12);self.seconds.setValue(1)
        self.entire_run=QtWidgets.QCheckBox("Entire run");self.entire_run.setToolTip("Every recorded sample of each run. Memory limits still apply; use streaming batch report for long selections.");self.entire_run.toggled.connect(lambda on:(self.start.setEnabled(not on),self.seconds.setEnabled(not on)));bar.addWidget(self.entire_run)
        for label,widget in [("Channel",self.channel),("Start s",self.start),("Length s",self.seconds)]:bar.addWidget(QtWidgets.QLabel(label));bar.addWidget(widget)
        for label,fn in [("Add recorded run",self.add_run),("Add TDMS",self.add_tdms),("Compare",self.compare),("Import UFF",self.uff),("Export data",self.export_data)]:
            b=QtWidgets.QPushButton(label);b.clicked.connect(fn);bar.addWidget(b)
        self.all_channels=QtWidgets.QCheckBox("All captured channels");bar.addWidget(self.all_channels)
        batch=QtWidgets.QPushButton("Recorded batch time + FFT…");batch.clicked.connect(self.recorded_batch);bar.addWidget(batch)
        self.info=QtWidgets.QLabel("Choose a capture folder; incomplete captures are read-only and flagged.");self.info.setWordWrap(True);self.layout().insertWidget(1,self.info)
    def close_runs(self):
        runs,self.runs=self.runs,[]
        for run in runs:run.close()
    def closeEvent(self,event):
        self.close_runs()
        super().closeEvent(event)
    def done(self,result):
        self.close_runs()
        super().done(result)
    def fail(self,e):self.info.setText(str(e))
    def add_run(self):
        p=QtWidgets.QFileDialog.getExistingDirectory(self,"Capture folder")
        if p:
            try:
                r=Run(p);self.runs.append(r);self.info.setText(f"{len(self.runs)} runs loaded | {r.state} | {r.count} complete rows | trailing bytes {r.trailing}")
            except Exception as e:self.fail(e)
    def add_tdms(self):
        p,_=QtWidgets.QFileDialog.getOpenFileName(self,"Recorded TDMS","","TDMS (*.tdms)")
        if p:
            try:
                r=Run(p);self.runs.append(r);self.info.setText(f"{len(self.runs)} runs loaded | {r.state} | {r.count} committed rows")
            except Exception as e:self.fail(e)
    def recorded_batch(self):
        if not self.runs:self.fail("Add a recorded run first");return
        from recorded_batch import RecordedBatchDialog
        dialog=RecordedBatchDialog(self);dialog.exec()
    def selected_range(self,r,channels=1):
        return r.selection(self.start.value(),self.seconds.value(),channels,entire=self.entire_run.isChecked())
    def chosen_signals(self):
        data=[]
        for r in self.runs:
            channels=r.ids if self.all_channels.isChecked() else [self.channel.currentText()]
            start,n=self.selected_range(r,len(channels))
            for ch in channels:
                if ch in r.ids:
                    x,y=r.extract_range(ch,start,n)
                    data.append((r.path.name+" "+ch,x,y,r.rows[ch][3]))
        return data+self.input_series
    def compare(self):
        try:
            s=self.chosen_signals()
            if not s:raise ValueError("No matching signals")
            self.add_plot("Run overlay",[(name,x,np.abs(y) if np.iscomplexobj(y) else y) for name,x,y,_ in s])
            for name,x,y,_ in s:self.add_plot(name,[(name,x,np.abs(y) if np.iscomplexobj(y) else y)])
        except Exception as e:self.fail(e)
    def uff(self):
        p,_=QtWidgets.QFileDialog.getOpenFileName(self,"Import UFF","","UFF (*.uff *.unv *.58 *.58b)")
        if p:
            try:self.input_series.extend(import_uff(p));self.compare()
            except Exception as e:self.fail(e)
    def export_data(self):
        p,_=QtWidgets.QFileDialog.getSaveFileName(self,"Export selected range","data.csv","CSV (*.csv);;ASCII (*.txt);;MATLAB (*.mat);;Binary (*.npz);;UFF 58 (*.58);;UFF 58B (*.58b)")
        if p:
            try:
                s=self.chosen_signals()
                if not s:
                    key=self.pick.currentText();s=[(name,x,y,"") for name,x,y in self.series.get(key,[])]
                export_series(p,s);self.info.setText("Export completed")
            except Exception as e:self.fail(e)
class CalibrationDialog(QtWidgets.QDialog):
    def __init__(self,w):
        super().__init__(w);self.w=w;self.setWindowTitle("Reference calibration / channel isolation");l=QtWidgets.QFormLayout(self)
        self.ch=QtWidgets.QSpinBox();self.ch.setRange(1,160);l.addRow("Channel",self.ch)
        self.volts=QtWidgets.QDoubleSpinBox();self.expected=QtWidgets.QDoubleSpinBox();self.tolerance=QtWidgets.QDoubleSpinBox()
        for label,x in [("Measured voltage (V)",self.volts),("Known engineering reference",self.expected),("Allowed absolute error",self.tolerance)]:x.setDecimals(6);x.setRange(0 if x is self.tolerance else -1e6,1e6);l.addRow(label,x)
        self.tolerance.setValue(.1);self.note=QtWidgets.QLabel("Disconnect first. Reference values are supplied by operator; no NI calibrator control.");self.note.setWordWrap(True);l.addRow(self.note)
        b=QtWidgets.QPushButton("Check and disable if failed");l.addRow(b);b.clicked.connect(self.check)
    def check(self):
        if not self.w.config.isEnabled():self.note.setText("Disconnect before calibration.");return
        try:
            rows=self.w.channel_rows();i=self.ch.value()-1;rows[i],v,passed=calibrate_row(rows[i],self.volts.value(),self.expected.value(),self.tolerance.value());self.w.config.put(rows);self.note.setText(f"{'PASS' if passed else 'FAIL — channel disabled'} | calculated {v:g}");self.ch.setValue(min(160,i+2))
        except ValueError as e:self.note.setText(str(e))
