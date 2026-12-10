"""Recorded time/FFT batch reporting; source files are read-only.

Each channel is processed independently with the native Rust FFT engine. The
report's time plot uses a min/max envelope for long selections, but the FFT and
peak picker consume the original calibrated samples. No live snapshots are used.
"""
import math,os,pathlib,tempfile
from contextlib import ExitStack
from dataclasses import dataclass
import numpy as np
from PySide6 import QtCore,QtGui,QtWidgets,QtPrintSupport
import pyqtgraph as pg
from display_workbench import peaks,image_bytes
from vibration import MultiEngine,load_dll

WINDOWS=("Rectangular","Hann","Blackman","Exponential","Kaiser-Bessel")
MODES=("Linear","Exponential","Peak hold")
@dataclass(frozen=True)
class Settings:
    start:float=0.
    seconds:float=1.
    lines:int=1024
    averages:int=1
    mode:int=0
    overlap:float=0.
    window:int=1
    fmin:float=0.
    fmax:float=10000.
    amin:float=0.
    amax:float=1e9
    entire:bool=False

def bounds(run,s):
    if not all(math.isfinite(v) for v in (s.start,s.seconds,s.overlap,s.fmin,s.fmax,s.amin,s.amax)):raise ValueError("Nonfinite report settings")
    if not 100<=s.lines<=16384 or not 1<=s.averages<=1000 or not 0<=s.overlap<=90 or not 0<=s.mode<len(MODES) or not 0<=s.window<len(WINDOWS):raise ValueError("Invalid FFT settings")
    if not 0<=s.fmin<s.fmax<=run.fs/2 or not 0<=s.amin<=s.amax:raise ValueError("Peak limits must be ordered, nonnegative and frequency within Nyquist")
    first=0 if s.entire else round(s.start*run.fs)
    count=run.count if s.entire else round(s.seconds*run.fs)
    if first<0 or count<2*s.lines or first+count>run.count:raise ValueError("Selected range is outside the recorded samples or shorter than one FFT window")
    return first,count

def channel_report(run,ch,s,lib):
    if ch not in run.ids:raise ValueError("Channel was not recorded")
    first,count=bounds(run,s);n=s.lines*2;hop=max((n+9)//10,round(n*(1-s.overlap/100)))
    # One channel and at most 65,536 samples at a time. Full-run mode does not
    # allocate duration-proportional memory. Time rendering preserves extrema.
    binsize=max(1,(count+5999)//6000);step=max(1,1_048_576//binsize)*binsize
    # For exceptionally long recordings, keep extract's 2M sample bound.
    if step>2_000_000:raise ValueError("Recording too long for report envelope")
    block=min(65536,count);tt=[];yy=[];submitted=0
    with ExitStack() as stack:
        # Native peak hold needs target >=2; target=1 intentionally returns latest window.
        hold=stack.enter_context(MultiEngine(lib,1,run.fs,n,hop=hop,max_block=block,window=s.window,averages=2,mode=2))
        engine=hold if s.mode==2 else stack.enter_context(MultiEngine(lib,1,run.fs,n,hop=hop,max_block=block,window=s.window,averages=s.averages,mode=s.mode))
        for start in range(0,count,step):
            t,y=run.extract(ch,first+start,min(step,count-start))
            if not np.isfinite(y).all():raise ValueError(f"{ch}: nonfinite recorded samples")
            if binsize==1:tt.append(t);yy.append(y)
            else:
                complete=len(y)//binsize;used=complete*binsize
                if complete:
                    a=y[:used].reshape(complete,binsize);base=np.arange(complete)*binsize
                    ids=np.sort(np.stack([base+a.argmin(axis=1),base+a.argmax(axis=1)],axis=1),axis=1).ravel()
                    tt.append(t[ids]);yy.append(y[ids])
                if used<len(y):
                    a=y[used:];ids=used+np.sort([a.argmin(),a.argmax()]);tt.append(t[ids]);yy.append(y[ids])
            for k in range(0,len(y),block):
                q=y[k:k+block][None,:]
                submitted+=1
                if not hold.submit(start+k,q):raise RuntimeError("Native peak hold queue full")
                if engine is not hold and not engine.submit(start+k,q):raise RuntimeError("Native FFT queue full")
                maximum=hold.wait(submitted,10.);result=maximum if engine is hold else engine.wait(submitted,10.)
        if result["amplitude"] is None:raise ValueError("No complete FFT window")
        f=maximum["frequency"];amp=maximum["amplitude"][0].copy();average=result["amplitude"][0].copy()
        averaged=int(result["info"].averaged);segments=int(maximum["info"].segments)
        # Include a final end-aligned full window when hop spacing leaves a tail.
        if (count-n)%hop:
            _,tail=run.extract(ch,first+count-n,n)
            with MultiEngine(lib,1,run.fs,n,max_block=n,window=s.window,averages=1) as last:
                if not last.submit(count-n,tail[None,:]):raise RuntimeError("Final FFT queue full")
                z=last.wait(1,10.);np.maximum(amp,z["amplitude"][0],out=amp);segments+=1
    points=peaks(f,amp,s.fmin,s.fmax,s.amin,s.amax)
    return dict(channel=ch,name=run.rows[ch][1],unit=run.rows[ch][3],run=run.path.name,state=run.state,fs=run.fs,first=first,count=count,t=np.concatenate(tt),y=np.concatenate(yy),f=f,amplitude=amp,averaged_amplitude=average,peaks=points,averaged=averaged,segments=segments,settings=s)

def report_rows(run,ids,s,lib):
    bounds(run,s);ids=list(ids)
    if not ids or len(set(ids))!=len(ids) or any(ch not in run.ids for ch in ids):raise ValueError("Select recorded channels")
    for ch in ids:yield channel_report(run,ch,s,lib)

def _plot_image(row,fft):
    unit=row["unit"];p=pg.PlotWidget(background="w");p.resize(1120,300)
    try:
        # Explicitly dark axis ink on the white report, independent of UI theme.
        for axis in ("left","bottom"):
            p.getAxis(axis).setPen(pg.mkPen("#42566e"));p.getAxis(axis).setTextPen(pg.mkPen("#42566e"))
        p.setTitle("FFT — whole-selection peak hold" if fft else "Recorded time waveform",color="#12263e")
        p.setLabel("bottom","Frequency" if fft else "Time",units="Hz" if fft else "s")
        p.setLabel("left","Amplitude",units=unit);p.showGrid(x=True,y=True,alpha=.2)
        p.plot(row["f"] if fft else row["t"],row["amplitude"] if fft else row["y"],pen=pg.mkPen("#1769d2",width=1.2))
        if fft:
            s=row["settings"]
            if s.mode!=2:
                p.addLegend();p.plot(row["f"],row["averaged_amplitude"],pen=pg.mkPen("#64748b",width=1,style=QtCore.Qt.PenStyle.DashLine),name="Final selected average");p.plot(row["f"],row["amplitude"],pen=pg.mkPen("#1769d2",width=1.2),name="Whole-selection peak hold")
            p.setXRange(s.fmin,s.fmax,padding=0)
            pts=row["peaks"]
            if pts:
                x,y=np.asarray(pts).T;p.addItem(pg.ScatterPlotItem(x,y,size=6,pen=pg.mkPen("#b45309"),brush="#f59e0b"))
                # All peaks are marked; number the 12 strongest for easy lookup.
                for j,(a,b) in enumerate(pts[:12],1):
                    label=pg.TextItem(str(j),color="#92400e",anchor=(.5,1));label.setPos(a,b);p.addItem(label,ignoreBounds=True)
            p.enableAutoRange(axis="y")
        else:p.plotItem.vb.autoRange()
        im=QtGui.QImage.fromData(image_bytes(p),"PNG")
        if im.isNull():raise OSError("Unable to render report graph")
        return im
    finally:p.close();p.deleteLater()

def write_report(rows,pdf=None,parent=None,progress=None):
    """One print job. First page per channel has both graphs and 12 peaks.
    Remaining qualifying peaks go on continuation pages, never silently dropped.
    PDF is atomically replaced only after successful completion.
    """
    printer=QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.PrinterMode.HighResolution)
    printer.setPageOrientation(QtGui.QPageLayout.Orientation.Landscape)
    tmp=None;painter=QtGui.QPainter();channels=page_count=0
    try:
        if pdf is not None:
            dest=pathlib.Path(pdf);fd,tmp=tempfile.mkstemp(prefix=dest.stem+".",suffix=".pdf",dir=dest.parent);os.close(fd)
            printer.setOutputFormat(QtPrintSupport.QPrinter.OutputFormat.PdfFormat);printer.setOutputFileName(tmp)
        elif QtPrintSupport.QPrintDialog(printer,parent).exec()!=QtWidgets.QDialog.DialogCode.Accepted:return 0,0
        if not painter.begin(printer):raise OSError("Cannot start report printer")
        def new_page(row,continued):
            nonlocal page_count
            if page_count and not printer.newPage():raise OSError("Cannot create report page")
            page_count+=1;rect=printer.pageRect(QtPrintSupport.QPrinter.Unit.DevicePixel)
            painter.save();painter.translate(rect.left(),rect.top());painter.scale(rect.width()/1200,rect.height()/800)
            painter.setPen(QtGui.QColor("#12263e"));font=QtGui.QFont("Segoe UI");font.setPixelSize(20);painter.setFont(font)
            painter.drawText(QtCore.QRectF(25,4,1150,32),QtCore.Qt.AlignmentFlag.AlignLeft,f"Recorded vibration report | {row['channel']} — {row['name']}"+(" | Peak list continued" if continued else ""))
            font=QtGui.QFont("Segoe UI");font.setPixelSize(13);painter.setFont(font)
            painter.drawText(QtCore.QRectF(25,40,1150,25),QtCore.Qt.AlignmentFlag.AlignLeft,f"Run: {row['run']} | {row['state']} | {row['fs']:g} S/s | samples {row['first']:,}–{row['first']+row['count']-1:,} | Page {page_count}")
            s=row["settings"]
            painter.drawText(QtCore.QRectF(25,66,1150,24),QtCore.Qt.AlignmentFlag.AlignLeft,f"FFT {2*s.lines} samples | {WINDOWS[s.window]} | Peak hold (whole interval) | {MODES[s.mode]} selected | {s.overlap:g}% overlap | {row['segments']} windows | peak limits {s.fmin:g}–{s.fmax:g} Hz, {s.amin:g}–{s.amax:g} {row['unit']}")
        def table(row,start,stop,y,cols):
            pts=row["peaks"];chunk=pts[start:stop];per=(len(chunk)+cols-1)//cols if chunk else 1
            font=QtGui.QFont("Segoe UI");font.setPixelSize(13);painter.setFont(font);painter.setPen(QtGui.QColor("#12263e"))
            if not chunk:painter.drawText(QtCore.QRectF(28,y,1140,20),QtCore.Qt.AlignmentFlag.AlignLeft,"No qualifying peaks in selected frequency/amplitude range.")
            for c in range(cols):
                x=28+c*(1140/cols)
                painter.drawText(QtCore.QRectF(x,y,1140/cols-8,20),QtCore.Qt.AlignmentFlag.AlignLeft,f"No.     Frequency (Hz)       Peak ({row['unit']})")
                for j,(f,a) in enumerate(chunk[c*per:(c+1)*per]):
                    painter.drawText(QtCore.QRectF(x,y+20+j*19,1140/cols-8,19),QtCore.Qt.AlignmentFlag.AlignLeft,f"{start+c*per+j+1:>4}      {f:.8g}              {a:.8g}")
        for row in rows:
            if progress is not None and not progress(channels,row["channel"]):raise InterruptedError("Batch report cancelled")
            new_page(row,False)
            try:
                for i,fft in enumerate((False,True)):painter.drawImage(QtCore.QRectF(30,94+i*260,1140,250),_plot_image(row,fft))
                painter.drawText(QtCore.QRectF(28,615,1140,20),QtCore.Qt.AlignmentFlag.AlignLeft,f"{len(row['peaks'])} qualifying FFT peaks (strongest first)")
                table(row,0,12,638,3)
            finally:painter.restore()
            for start in range(12,len(row["peaks"]),96):
                new_page(row,True)
                try:table(row,start,start+96,105,3)
                finally:painter.restore()
            channels+=1
            # Release queued Qt plot deletions, keeping memory bounded.
            QtCore.QCoreApplication.sendPostedEvents(None,QtCore.QEvent.Type.DeferredDelete)
        if not channels:raise ValueError("No channels to report")
        if not painter.end():raise OSError("Report printer did not finish")
        if tmp:
            os.replace(tmp,dest);tmp=None
        return channels,page_count
    finally:
        if painter.isActive():painter.end()
        if tmp and os.path.exists(tmp):os.unlink(tmp)

class RecordedBatchDialog(QtWidgets.QDialog):
    def __init__(self,owner):
        super().__init__(owner);self.review=owner;self.setWindowTitle("Recorded time + FFT batch report");self.resize(820,640);self.setModal(True)
        l=QtWidgets.QVBoxLayout(self);form=QtWidgets.QFormLayout();l.addLayout(form)
        self.run=QtWidgets.QComboBox();self.run.addItems([r.path.name for r in owner.runs]);form.addRow("Recorded run",self.run)
        self.whole=QtWidgets.QCheckBox("Entire recorded run");form.addRow("Time selection",self.whole)
        self.start=self.number(0,1e12,owner.start.value(),6);self.seconds=self.number(.000001,1e12,owner.seconds.value(),6)
        row=QtWidgets.QHBoxLayout();row.addWidget(QtWidgets.QLabel("Start (s)"));row.addWidget(self.start);row.addWidget(QtWidgets.QLabel("Length (s)"));row.addWidget(self.seconds);form.addRow("Selected interval",row)
        self.lines=self.number(100,16384,int(owner.lines.value()) if hasattr(owner,"lines") else 1024,0);self.avg=self.number(1,1000,int(owner.averages.value()) if hasattr(owner,"averages") else 1,0)
        self.window=QtWidgets.QComboBox();self.window.addItems(WINDOWS);self.window.setCurrentIndex(owner.random_window.currentIndex() if hasattr(owner,"random_window") else 1)
        self.mode=QtWidgets.QComboBox();self.mode.addItems(MODES);self.mode.setCurrentIndex(owner.random_avg.currentIndex() if hasattr(owner,"random_avg") else 0)
        self.overlap=self.number(0,90,owner.overlap.value() if hasattr(owner,"overlap") else 0,1)
        row=QtWidgets.QHBoxLayout()
        for k,v in (("Lines",self.lines),("Averages",self.avg),("Overlap %",self.overlap),("Window",self.window),("Average",self.mode)):row.addWidget(QtWidgets.QLabel(k));row.addWidget(v)
        form.addRow("FFT at recorded rate",row)
        self.fmin=self.number(0,1e6,max(0,owner.lo.value()),3);self.fmax=self.number(0,1e6,max(0,owner.hi.value()),3)
        self.amin=self.number(0,1e12,max(0,owner.amin.value()),6);self.amax=self.number(0,1e12,max(0,owner.amax.value()),6)
        for label,lo,hi in (("Peak frequency (Hz)",self.fmin,self.fmax),("Peak amplitude (linear units)",self.amin,self.amax)):
            row=QtWidgets.QHBoxLayout();row.addWidget(lo);row.addWidget(QtWidgets.QLabel("to"));row.addWidget(hi);form.addRow(label,row)
        self.list=QtWidgets.QListWidget();l.addWidget(self.list,1)
        row=QtWidgets.QHBoxLayout();l.addLayout(row)
        for label,val in (("Select all",True),("Select none",False)):
            b=QtWidgets.QPushButton(label);b.clicked.connect(lambda checked=False,v=val:self.select_all(v));row.addWidget(b)
        row.addStretch();self.count=QtWidgets.QLabel("");row.addWidget(self.count)
        self.note=QtWidgets.QLabel("Uses calibrated recorded data at source rate; no analysis low-pass or resampling. Peak picking uses the maximum amplitude at each frequency across all windows, including the final end-aligned window. The selected final average is a separate trace. Long selections use a min/max time-display envelope.");self.note.setWordWrap(True);l.addWidget(self.note)
        row=QtWidgets.QHBoxLayout();l.addLayout(row);self.pdf=QtWidgets.QPushButton("Generate batch PDF…");self.print=QtWidgets.QPushButton("Batch print…");close=QtWidgets.QPushButton("Close")
        for b in (self.pdf,self.print,close):row.addWidget(b)
        self.pdf.clicked.connect(lambda:self.generate(True));self.print.clicked.connect(lambda:self.generate(False));close.clicked.connect(self.reject)
        self.list.itemChanged.connect(self.selection_changed);self.run.currentIndexChanged.connect(self.load_run);self.whole.toggled.connect(lambda on:(self.start.setEnabled(not on),self.seconds.setEnabled(not on)))
        self.load_run();self.whole.setChecked(owner.entire_run.isChecked())
    def number(self,lo,hi,val,dec):
        q=QtWidgets.QDoubleSpinBox();q.setDecimals(dec);q.setRange(lo,hi);q.setValue(val);return q
    def load_run(self,*args):
        if self.run.currentIndex()<0:return
        r=self.review.runs[self.run.currentIndex()];self.fmax.setMaximum(r.fs/2);self.fmin.setMaximum(r.fs/2)
        self.list.clear()
        for ch in r.ids:
            item=QtWidgets.QListWidgetItem(f"{ch} | {r.rows[ch][1]} | {r.rows[ch][3]}");item.setData(QtCore.Qt.ItemDataRole.UserRole,ch);item.setCheckState(QtCore.Qt.CheckState.Checked if self.review.all_channels.isChecked() or ch==self.review.channel.currentText() else QtCore.Qt.CheckState.Unchecked);self.list.addItem(item)
        self.selection_changed()
    def select_all(self,on):
        for i in range(self.list.count()):self.list.item(i).setCheckState(QtCore.Qt.CheckState.Checked if on else QtCore.Qt.CheckState.Unchecked)
    def selected(self):
        return [self.list.item(i).data(QtCore.Qt.ItemDataRole.UserRole) for i in range(self.list.count()) if self.list.item(i).checkState()==QtCore.Qt.CheckState.Checked]
    def selection_changed(self,*args):
        n=len(self.selected());self.count.setText(f"{n} / {self.list.count()} channels");self.pdf.setEnabled(bool(n));self.print.setEnabled(bool(n))
    def settings(self):
        return Settings(self.start.value(),self.seconds.value(),int(self.lines.value()),int(self.avg.value()),self.mode.currentIndex(),self.overlap.value(),self.window.currentIndex(),self.fmin.value(),self.fmax.value(),self.amin.value(),self.amax.value(),self.whole.isChecked())
    def generate(self,pdf=True,path=None):
        try:
            r=self.review.runs[self.run.currentIndex()];ids=self.selected();s=self.settings();bounds(r,s)
            if not ids:raise ValueError("Select at least one recorded channel")
            if pdf and not path:
                path,_=QtWidgets.QFileDialog.getSaveFileName(self,"Recorded batch report","recorded-time-fft.pdf","PDF (*.pdf)")
                if not path:return 0,0
            lib=load_dll(self.review.owner.dll)
            progress=QtWidgets.QProgressDialog("Preparing recorded channels…","Cancel",0,len(ids),self);progress.setWindowModality(QtCore.Qt.WindowModality.WindowModal);progress.setMinimumDuration(0)
            def update(i,ch):
                progress.setLabelText(f"Reporting {ch} ({i+1}/{len(ids)})");progress.setValue(i);return not progress.wasCanceled()
            try:result=write_report(report_rows(r,ids,s,lib),path if pdf else None,self,update)
            finally:progress.close()
            self.note.setText(f"Completed: {result[0]} recorded channels, {result[1]} report pages" if result[0] else "Print cancelled");self.review.info.setText(self.note.text());return result
        except Exception as e:self.note.setText(str(e));self.review.fail(e);return 0,0
