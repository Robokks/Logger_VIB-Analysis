"""Independent Windows waveform simulator; use --headless for console operation."""
import argparse,sys,threading
from wave_tcp import Server,FS,BLOCK
from simulator_signals import MODES
def gui(args):
    from PySide6 import QtCore,QtWidgets
    app=QtWidgets.QApplication(sys.argv[:1]);win=QtWidgets.QWidget();win.setWindowTitle("Vibration DAS | TCP Simulator");win.resize(650,430)
    layout=QtWidgets.QVBoxLayout(win);title=QtWidgets.QLabel("Waveform simulator");title.setStyleSheet("font-size:24px;font-weight:700;");layout.addWidget(title)
    layout.addWidget(QtWidgets.QLabel("Synthetic source • Selectable sample rate • 50 ms blocks"))
    form=QtWidgets.QFormLayout();host=QtWidgets.QLineEdit(args.host);port=QtWidgets.QSpinBox();port.setRange(1,65535);port.setValue(args.port)
    ch=QtWidgets.QSpinBox();ch.setRange(1,160);ch.setValue(args.channels)
    threshold=QtWidgets.QDoubleSpinBox();threshold.setRange(-100000,100000);threshold.setDecimals(3);threshold.setValue(.5)
    trigger=QtWidgets.QSpinBox();trigger.setRange(1,args.channels);ch.valueChanged.connect(trigger.setMaximum)
    polarity=QtWidgets.QComboBox();polarity.addItems(["Rising","Falling"]);rate=QtWidgets.QComboBox();rate.addItems(["25600","51200","102400","204800"]);rate.setCurrentText(str(args.rate))
    signal=QtWidgets.QComboBox();signal.addItems(MODES);signal.setCurrentText(args.signal);reliable=QtWidgets.QCheckBox("Reliable TCP: acknowledged replay");reliable.setChecked(args.reliable)
    for name,widget in [("Signal mode",signal),("Transport",reliable),("Bind address",host),("TCP port",port),("Channels",ch),("Sample rate (S/s/ch)",rate),("Trigger channel",trigger),("Threshold",threshold),("Edge",polarity)]:form.addRow(name,widget)
    layout.addLayout(form);buttons=QtWidgets.QHBoxLayout();start=QtWidgets.QPushButton("Start server");stop=QtWidgets.QPushButton("Stop");arm=QtWidgets.QPushButton("Re-arm trigger");manual=QtWidgets.QPushButton("Manual trigger");impulse=QtWidgets.QPushButton("Inject impulse")
    for b in (start,stop,arm,manual,impulse):buttons.addWidget(b)
    layout.addLayout(buttons);status=QtWidgets.QLabel("Idle");status.setWordWrap(True);layout.addWidget(status)
    state={"server":None,"thread":None}
    def begin():
        if state["thread"] and state["thread"].is_alive():return
        s=Server(host.text().strip(),port.value(),ch.value(),args.dll,threshold=threshold.value(),trigger_channel=trigger.value()-1,falling=polarity.currentIndex()==1,fs=int(rate.currentText()),signal_mode=signal.currentText(),reliable=reliable.isChecked())
        state["server"]=s;state["thread"]=threading.Thread(target=s.serve,daemon=True);state["thread"].start()
    def halt():
        if state["server"]:state["server"].stop()
    def tick():
        s=state["server"];running=bool(state["thread"] and state["thread"].is_alive())
        start.setEnabled(not running);stop.setEnabled(running);arm.setEnabled(running);manual.setEnabled(running);impulse.setEnabled(running)
        for control in (host,port,ch,trigger,threshold,polarity,rate,signal,reliable):control.setEnabled(not running)
        if s:status.setText(f"{s.status} | {s.host}:{s.port} | {s.sent:,} generated blocks | {s.channels*s.fs*4/1e6:.2f} MB/s target"+(f" | spool {s.replay.queue.qsize()}/8 | reconnects {s.replays} | backpressure {s.replay.backpressure}" if s.replay else "")+(f" | {s.error}" if s.error else ""))
    start.clicked.connect(begin);stop.clicked.connect(halt);arm.clicked.connect(lambda:state["server"] and state["server"].arm.set());manual.clicked.connect(lambda:state["server"] and state["server"].manual.set())
    impulse.clicked.connect(lambda:state["server"] and state["server"].impulse.set())
    timer=QtCore.QTimer(win);timer.timeout.connect(tick);timer.start(100);tick()
    app.aboutToQuit.connect(halt);win.show();rc=app.exec();halt()
    if state["thread"]:state["thread"].join(3)
    return rc
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--host",default="127.0.0.1");p.add_argument("--port",type=int,default=5501);p.add_argument("--channels",type=int,default=128);p.add_argument("--dll");p.add_argument("--headless",action="store_true");p.add_argument("--blocks",type=int);p.add_argument("--rate",type=int,default=102400,choices=[25600,51200,102400,204800])
    p.add_argument("--signal",choices=MODES,default=MODES[0]);p.add_argument("--reliable",action="store_true")
    a=p.parse_args()
    if not a.headless:return gui(a)
    s=Server(a.host,a.port,a.channels,a.dll,limit=a.blocks,fs=a.rate,signal_mode=a.signal,reliable=a.reliable)
    print(f"TCP simulator: {a.host}:{a.port} ({a.channels} channels)",flush=True)
    try:s.serve()
    except KeyboardInterrupt:s.stop()
    if s.error:raise RuntimeError(s.error)
    return 0
if __name__=="__main__":sys.exit(main())
