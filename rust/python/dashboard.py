"""Windows desktop real-time vibration dashboard using TCP and actual Rust DLL."""
import argparse,csv,pathlib,socket,sys,threading,time
import numpy as np
from PySide6 import QtCore,QtWidgets
import pyqtgraph as pg
from vibration import load_dll,MultiEngine
from wave_tcp import receive,Continuity,NO_TRIGGER
class Latest:
    def __init__(self):self.lock=threading.Lock();self.value=None;self.replaced=0
    def put(self,value):
        with self.lock:
            if self.value is not None:self.replaced+=1
            self.value=value
    def take(self):
        with self.lock:
            v=self.value;self.value=None;return v
class Receiver(QtCore.QThread):
    failure=QtCore.Signal(str)
    online=QtCore.Signal(int,float,int)
    def __init__(self,host,port,n,overlap,window,averages,mode,dll=None,parent=None):
        super().__init__(parent);self.host=host;self.port=port;self.n=n;self.overlap=overlap
        self.window=window;self.averages=averages;self.mode=mode;self.dll=dll
        self.stop_flag=threading.Event();self.latest=Latest();self.sock=None;self.guard=threading.Lock();self.trigger=None
    def stop(self):
        self.stop_flag.set()
        with self.guard:
            if self.sock:
                try:self.sock.shutdown(socket.SHUT_RDWR)
                except OSError:pass
    def run(self):
        try:
            lib=load_dll(self.dll);continuity=Continuity()
            with socket.create_connection((self.host,self.port),timeout=3) as s:
                with self.guard:self.sock=s
                s.settimeout(3)
                f=receive(s);continuity.check(f);c,b=f.data.shape
                self.online.emit(c,f.fs,b)
                hop=max((self.n+9)//10,round(self.n*(100-self.overlap)/100))
                with MultiEngine(lib,c,f.fs,self.n,hop=hop,max_block=b,window=self.window,averages=self.averages,mode=self.mode) as engine:
                    count=0;start=time.monotonic()
                    while not self.stop_flag.is_set():
                        if f.trigger!=NO_TRIGGER:self.trigger=f.trigger
                        if not engine.submit(f.first,f.data):raise RuntimeError("DSP queue full")
                        count+=1;r=engine.wait(count,3.)
                        if r["info"].stream.next_sample!=f.first+b or r["info"].stream.invalid_blocks:raise RuntimeError("DSP sample continuity failure")
                        self.latest.put((f,r,self.trigger,count,time.monotonic()-start))
                        f=receive(s);continuity.check(f)
        except Exception as exc:
            if not self.stop_flag.is_set():self.failure.emit(str(exc))
        finally:
            with self.guard:self.sock=None
class Dashboard(QtWidgets.QMainWindow):
    def __init__(self,dll=None):
        super().__init__();self.dll=dll;self.worker=None;self.frame=None;self.fault=False;self.channels=0
        self.setWindowTitle("Vibration DAS | Live workstation");self.resize(1420,900);self.setMinimumSize(850,620)
        self.setStyleSheet("QMainWindow,QWidget#root{background:#f3f6fa;color:#17243a} QGroupBox{font-weight:600;border:1px solid #d9e1ed;border-radius:8px;margin-top:12px;padding:10px;background:white} QGroupBox::title{subcontrol-origin:margin;left:12px;padding:0 5px} QPushButton{padding:7px 15px;border-radius:5px;background:#e2e8f0;color:#17243a;font-weight:600} QPushButton:disabled{color:#9ba7b5} QPushButton#connect{background:#2563eb;color:white} QLineEdit,QComboBox,QSpinBox{padding:5px;border:1px solid #ccd6e3;border-radius:4px;background:white} QTableWidget{background:white;gridline-color:#e2e8f0} QHeaderView::section{background:#eaf0f7;padding:6px;border:0} QLabel#title{font-size:24px;font-weight:700} QLabel#state{font-weight:700;color:#2563eb}")
        root=QtWidgets.QWidget(objectName="root");self.setCentralWidget(root);layout=QtWidgets.QVBoxLayout(root);layout.setContentsMargins(18,14,18,12);layout.setSpacing(10)
        top=QtWidgets.QHBoxLayout();title=QtWidgets.QLabel("Vibration DAS",objectName="title");top.addWidget(title);top.addStretch();self.state=QtWidgets.QLabel("DISCONNECTED",objectName="state");top.addWidget(self.state);layout.addLayout(top)
        layout.addWidget(QtWidgets.QLabel("TCP waveform input  •  Rust real-time analysis  •  Synthetic simulator (no PXI hardware)"))
        g=QtWidgets.QGroupBox("Acquisition connection and analysis");row=QtWidgets.QGridLayout(g)
        self.host=QtWidgets.QLineEdit("127.0.0.1");self.port=QtWidgets.QSpinBox();self.port.setRange(1,65535);self.port.setValue(5501)
        self.fft=QtWidgets.QComboBox();self.fft.addItems(["512","1024","2048","4096","8192","16384","32768"]);self.fft.setCurrentText("2048")
        self.overlap=QtWidgets.QSpinBox();self.overlap.setRange(0,90);self.overlap.setSuffix(" %")
        self.window=QtWidgets.QComboBox();self.window.addItems(["Rectangular","Hann","Blackman","Exponential","Kaiser"]);self.window.setCurrentIndex(1)
        self.avg=QtWidgets.QSpinBox();self.avg.setRange(1,1000);self.avg.setValue(1)
        self.mode=QtWidgets.QComboBox();self.mode.addItems(["Linear","Exponential","Peak hold"])
        self.config_controls=[self.host,self.port,self.fft,self.overlap,self.window,self.avg,self.mode]
        for i,(name,control) in enumerate(zip(["Host","Port","FFT samples","Overlap","Window","Averages","Average mode"],self.config_controls)):
            row.addWidget(QtWidgets.QLabel(name),0,i);row.addWidget(control,1,i)
        self.connect_btn=QtWidgets.QPushButton("Connect",objectName="connect");self.disconnect_btn=QtWidgets.QPushButton("Disconnect")
        row.addWidget(self.connect_btn,1,7);row.addWidget(self.disconnect_btn,1,8);layout.addWidget(g)
        self.connect_btn.clicked.connect(self.connect_source);self.disconnect_btn.clicked.connect(self.disconnect_source)
        kpi=QtWidgets.QHBoxLayout();self.metrics={}
        for name in ("Channels","Sample rate","Input rate","Blocks","Trigger sample"):
            group=QtWidgets.QGroupBox(name);v=QtWidgets.QVBoxLayout(group);label=QtWidgets.QLabel("—");label.setStyleSheet("font-size:19px;font-weight:600;");v.addWidget(label);kpi.addWidget(group);self.metrics[name]=label
        layout.addLayout(kpi)
        splitter=QtWidgets.QSplitter();layout.addWidget(splitter,1)
        left=QtWidgets.QWidget();ll=QtWidgets.QVBoxLayout(left);ll.setContentsMargins(0,0,0,0);controls=QtWidgets.QHBoxLayout()
        self.channel=QtWidgets.QComboBox();self.channel.addItem("CH001");self.freeze=QtWidgets.QCheckBox("Freeze plots");self.export_btn=QtWidgets.QPushButton("Export FFT CSV")
        controls.addWidget(QtWidgets.QLabel("Channel"));controls.addWidget(self.channel);controls.addStretch();controls.addWidget(self.freeze);controls.addWidget(self.export_btn);ll.addLayout(controls)
        self.tabs=QtWidgets.QTabWidget();ll.addWidget(self.tabs,1)
        page=QtWidgets.QWidget();p=QtWidgets.QVBoxLayout(page)
        self.wave,self.wave_line=self.plot("Time waveform","Amplitude","Time (ms)","#2563eb")
        self.spec,self.spec_line=self.plot("FFT peak amplitude","Amplitude","Frequency (Hz)","#059669")
        p.addWidget(self.wave,1);p.addWidget(self.spec,1);self.tabs.addTab(page,"Live waveform + FFT")
        page2=QtWidgets.QWidget();p2=QtWidgets.QVBoxLayout(page2);self.psd,self.psd_line=self.plot("Power spectral density","Amplitude²/Hz","Frequency (Hz)","#9333ea");p2.addWidget(self.psd);self.tabs.addTab(page2,"PSD")
        splitter.addWidget(left)
        right=QtWidgets.QGroupBox("Live channel statistics");rr=QtWidgets.QVBoxLayout(right);self.table=QtWidgets.QTableWidget(0,5);self.table.setHorizontalHeaderLabels(["Channel","RMS","Min","Max","Peak"]);self.table.verticalHeader().hide();self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers);self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows);self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch);rr.addWidget(self.table);splitter.addWidget(right);splitter.setSizes([1000,400])
        self.table.cellClicked.connect(lambda r,c:self.channel.setCurrentIndex(r))
        self.export_btn.clicked.connect(self.export);self.note=QtWidgets.QLabel("Start the independent TCP simulator, then connect.");self.note.setWordWrap(True);layout.addWidget(self.note)
        self.timer=QtCore.QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(100);self.buttons(False)
    def plot(self,title,y,x,color):
        plot=pg.PlotWidget(background="w");plot.setTitle(title,color="#17243a",size="11pt");plot.setLabel("left",y);plot.setLabel("bottom",x);plot.showGrid(x=True,y=True,alpha=.2);plot.setMouseEnabled(x=True,y=True)
        return plot,plot.plot(pen=pg.mkPen(color,width=1.5))
    def buttons(self,running):
        self.connect_btn.setEnabled(not running);self.disconnect_btn.setEnabled(running)
        for w in self.config_controls:w.setEnabled(not running)
        self.export_btn.setEnabled(self.frame is not None)
    def connect_source(self):
        if self.worker and self.worker.isRunning():return
        self.frame=None;self.fault=False;self.state.setText("CONNECTING");self.note.setText("Opening TCP waveform stream...");self.buttons(True)
        self.worker=Receiver(self.host.text().strip(),self.port.value(),int(self.fft.currentText()),self.overlap.value(),self.window.currentIndex(),self.avg.value(),self.mode.currentIndex(),self.dll,self)
        self.worker.online.connect(self.online);self.worker.failure.connect(self.error);self.worker.finished.connect(self.ended);self.worker.start()
    def online(self,c,fs,b):
        self.channels=c;self.channel.clear();self.channel.addItems([f"CH{i+1:03d}" for i in range(c)])
        self.table.setRowCount(c)
        for i in range(c):
            for j in range(5):self.table.setItem(i,j,QtWidgets.QTableWidgetItem(f"CH{i+1:03d}" if j==0 else "—"))
        self.metrics["Channels"].setText(str(c));self.metrics["Sample rate"].setText(f"{fs/1000:g} kHz");self.metrics["Input rate"].setText(f"{c*fs*4/1e6:.2f} MB/s");self.state.setText("CONNECTED");self.note.setText(f"TCP connected • {b} samples per channel per block • synthetic source")
    def error(self,msg):self.fault=True;self.state.setText("FAULT / STALE");self.note.setText(msg)
    def ended(self):
        self.buttons(False)
        if not self.fault:self.state.setText("DISCONNECTED / STALE");self.note.setText("Disconnected; last displayed data is stale.")
    def disconnect_source(self):
        if self.worker:self.worker.stop()
    def tick(self):
        if not self.worker:return
        value=self.worker.latest.take()
        if value is not None:self.frame=value
        if self.frame is None:return
        f,r,trigger,count,elapsed=self.frame;self.metrics["Blocks"].setText(f"{count:,}");self.metrics["Trigger sample"].setText("—" if trigger is None else f"{trigger:,}");self.export_btn.setEnabled(r["amplitude"] is not None)
        if self.freeze.isChecked():return
        c=self.channel.currentIndex()
        if c<0 or c>=f.data.shape[0] or self.table.rowCount()!=f.data.shape[0]:return
        x=f.data[c];self.wave_line.setData(np.arange(len(x))*1000/f.fs,x)
        if r["amplitude"] is not None:self.spec_line.setData(r["frequency"],r["amplitude"][c]);self.psd_line.setData(r["frequency"],r["psd"][c])
        if value is not None:
            for i,s in enumerate(r["stats"]):
                for j,k in enumerate(("rms","minimum","maximum","peak"),1):self.table.item(i,j).setText(f"{s[k]:.5g}")
    def export(self):
        if self.frame is None:return
        f,r,*_=self.frame
        if r["amplitude"] is None:return
        c=self.channel.currentIndex()
        if c<0:return
        path,_=QtWidgets.QFileDialog.getSaveFileName(self,"Export FFT snapshot",f"CH{c+1:03d}_sample{f.first}.csv","CSV (*.csv)")
        if not path:return
        try:
            with open(path,"w",newline="",encoding="utf-8") as file:
                writer=csv.writer(file);writer.writerow(["run_id","waveform_block_first_sample","fft_window_first_sample","channel","frequency_hz","peak_amplitude","psd"])
                for hz,a,p in zip(r["frequency"],r["amplitude"][c],r["psd"][c]):writer.writerow([f.run,f.first,r["info"].window_first,c+1,hz,a,p])
        except OSError as e:self.note.setText(str(e))
    def closeEvent(self,event):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            if not self.worker.wait(7000):event.ignore();self.note.setText("Receiver stopping; close again.");return
        event.accept()
def main():
    p=argparse.ArgumentParser();p.add_argument("--dll");p.add_argument("--host",default="127.0.0.1");p.add_argument("--port",type=int,default=5501);a=p.parse_args()
    app=QtWidgets.QApplication(sys.argv[:1]);pg.setConfigOptions(antialias=False);win=Dashboard(a.dll);win.host.setText(a.host);win.port.setValue(a.port);win.show();return app.exec()
if __name__=="__main__":sys.exit(main())
