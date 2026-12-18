"""Windows desktop real-time vibration dashboard using TCP and actual Rust DLL."""
import argparse,os,tempfile,ctypes as C,csv,pathlib,socket,sys,threading,time
from contextlib import ExitStack
import numpy as np
from PySide6 import QtCore,QtWidgets,QtGui
import pyqtgraph as pg
from vibration import load_dll,MultiEngine
from wave_tcp import receive,Continuity,NO_TRIGGER,Frame
from analysis_modes import Sine,Shock
from graph_properties import GraphManager,FormattedAxis
from desktop_menu import DesktopMenus
from acquisition_part1 import EventCapture,defaults,load,save
from channel_setup import ChannelTable,print_setup
import queue
CHANNEL_MIME="application/x-vibration-channels"
def channel_mime(rows):
    data=QtCore.QMimeData();data.setData(CHANNEL_MIME,",".join(str(r) for r in sorted(set(rows))).encode());return data
class ChannelTableSource(QtWidgets.QTableWidget):
    def mimeTypes(self):return [CHANNEL_MIME]
    def mimeData(self,items):return channel_mime(i.row() for i in items)
class ChannelList(QtWidgets.QListWidget):
    def mimeTypes(self):return [CHANNEL_MIME]
    def mimeData(self,items):return channel_mime(self.row(i) for i in items)
def drag_source(view):
    view.setDragEnabled(True);view.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragOnly);view.setDefaultDropAction(QtCore.Qt.DropAction.CopyAction);view.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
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
    def __init__(self,host,port,n,overlap,window,averages,mode,dll=None,parent=None,settings=None,calibration=None):
        super().__init__(parent);self.host=host;self.port=port;self.n=n;self.overlap=overlap
        self.window=window;self.averages=averages;self.mode=mode;self.dll=dll
        self.settings=settings or {};self.calibration=calibration;self.events=[];self.capture=None;self.commands=queue.Queue(maxsize=8);self.capture_status=('PREVIEW',0,0,'')
        self.stop_flag=threading.Event();self.manual_srs=threading.Event();self.plot_channels=();self.latest=Latest();self.sock=None;self.guard=threading.Lock();self.trigger=None
    def capture_command(self,command,value=None):
        if command=="arm":
            if self.capture_status[0] in ("ARMING","ARMED","CAPTURING"):raise ValueError("Recording already active")
            previous=self.capture_status;self.capture_status=("ARMING",0,0,"")
            try:self.commands.put_nowait((command,value))
            except queue.Full:self.capture_status=previous;raise
        else:self.commands.put_nowait((command,value))
    def stop(self):
        self.stop_flag.set()
        with self.guard:sock=self.sock
        if sock:
            try:sock.shutdown(socket.SHUT_RDWR)
            except OSError:pass
    def run(self):
        from acquisition_pipeline import Pipeline
        self.pipeline=Pipeline(self);self.pipeline.start()
        try:
            lib=load_dll(self.dll);ref=self.settings.get("reference",0);built=made=None;sine=shock=None;shock_ids=();mode_error="";shock_note="";manual=False
            start=time.monotonic();expected=None;count=0;stack=ExitStack()
            try:
                while not self.pipeline.writer_done.is_set() or not self.pipeline.analysis.empty():
                    try:f=self.pipeline.analysis.get(timeout=.1)
                    except queue.Empty:continue
                    c,b=f.data.shape
                    try:
                        mode=self.settings.get("analysis","Live / FFT")
                        shape=(c,b,f.fs,f.run)
                        if expected is not None and mode==built and shape==made and f.first>expected:
                            # Dropped analysis blocks: the DSP engines handle the gap; only a partial SRS capture is lost.
                            if shock and shock.remaining:
                                shock.abort();shock_note="Capture interrupted: analysis fell behind"
                                if manual:self.manual_srs.set() # retry a Capture now request
                        elif expected is None or mode!=built or shape!=made or f.first!=expected:
                            stack.close();stack=ExitStack();count=0;sine=shock=None;mode_error="";expected=None
                            hop=max((self.n+9)//10,round(self.n*(100-self.overlap)/100))
                            engine=stack.enter_context(MultiEngine(lib,c,f.fs,self.n,hop=hop,max_block=b,window=self.window,averages=self.averages,mode=self.mode,reference=ref if mode=="Random / FRF" and self.mode!=2 and ref<c else None))
                            built=mode;made=shape
                            try:
                                if mode!="Live / FFT" and ref>=c:raise ValueError("Selected reference / event channel unavailable")
                                if mode=="Swept sine":sine=stack.enter_context(Sine(lib,c,f.fs,b,ref,*self.settings["sine"]))
                            except (ValueError,RuntimeError) as exc:mode_error=str(exc)
                        if mode=="Transient / SRS" and ref<c:
                            # SRS is computed for the plotted channels only, unless every channel is requested.
                            want=tuple(range(c)) if self.settings.get("shock_all") else (ref,)+tuple(i for i in self.plot_channels if i!=ref and i<c)[:15]
                            if round(self.settings["shock"][4]*f.fs)*len(want)*4>128*1024**2:want=(ref,)
                            if shock is None or (want!=shock_ids and not shock.remaining):
                                try:
                                    if shock:shock.close()
                                    shock=Shock(lib,f.fs,b,want.index(ref),*self.settings["shock"],channels=len(want));stack.callback(shock.close);shock_ids=want;mode_error=""
                                except (ValueError,RuntimeError) as exc:shock=None;mode_error=str(exc)
                        expected=f.first+b
                        if not engine.submit(f.first,f.data):raise RuntimeError("DSP queue full")
                        count+=1;r=engine.wait(count,3.)
                        if r["info"].stream.next_sample!=expected or r["info"].stream.invalid_blocks:raise RuntimeError("DSP sample continuity failure")
                        r["mode"]=mode;r["mode_error"]=mode_error;r["shock_note"]=shock_note
                        if mode=="Random / FRF":r["cross"]=engine.cross_snapshot() if self.mode!=2 and ref<c else None
                        if sine:
                            r["sine"]=sine.process(f)
                            if self.capture:self.capture.store_sine(r["sine"])
                        if shock:
                            trigger,flags=f.trigger,f.flags
                            if self.manual_srs.is_set() and not shock.remaining:
                                self.manual_srs.clear();trigger,flags=f.first,f.flags|1;manual=True
                            elif flags&1 and not shock.remaining:manual=False
                            g=Frame(f.run,f.seq,f.first,trigger,f.fs,flags,np.ascontiguousarray(f.data[list(shock_ids)]))
                            r["shock"]=shock.process(g);r["shock_all"]=shock.all_result;r["shock_waves"]=shock.waves();r["shock_ref"]=ref;r["shock_ids"]=shock_ids
                            if r["shock"] is not None:shock_note=r["shock_note"]=""
                            else:r["shock_note"]=shock_note
                        r["events"]=tuple(self.events);r["analysis_skipped"]=self.pipeline.skipped
                        self.latest.put((f,r,self.trigger,self.pipeline.committed,time.monotonic()-start));self.pipeline.analysis_failure=""
                    except Exception as exc:
                        self.pipeline.analysis_failure=str(exc);self.pipeline.last_analysis_error=str(exc);expected=None
                        # DSP failure must not terminate or block the recorder.
                        time.sleep(.01)
            finally:stack.close()
        except Exception as exc:
            self.pipeline.analysis_failure=str(exc)
            while not self.pipeline.writer_done.wait(.1):pass
        finally:
            self.pipeline.join()
            if self.pipeline.failure and not self.stop_flag.is_set():self.failure.emit(self.pipeline.failure)

class Dashboard(QtWidgets.QMainWindow):
    PAGES=["Live monitor","Random / FRF","Swept sine","Transient / SRS","Acquisition setup","Channel setup","Diagnostics"]
    COLORS=["#1476b8","#da7937","#16937c","#9b60b4"]
    def __init__(self,dll=None):
        super().__init__();from view_motion import ViewMotion;self.motion=ViewMotion(self);self.win_key=None;self.units=["g"]*160;   # channel units until a source is connected
        self.dll=dll;self.worker=None;self.frame=None;self.fault=False;self.channels=0;self.displayed=None;self.sine_history=[];self.last_sine=None;self.dark=False;self.redraw=False;self.last_render=0.;self.render_period=.2;self.plots=[];self.empty_items={};self.selection_busy=False;self.pools={};self.legends={};self.channel_lists=[];self.enlarge_buttons={};self.list_busy=False;self.grid_order=[];self.srs_extra=None;self.page_number=0;self.grid_plots=[];self.extra_curves={};self.cursor_manual=False;self.psd_manual=False;self.graphs=GraphManager(self);self.saved_selection=None
        self.configure_font();self.setWindowTitle("Vibration DAS");self.resize(1480,900);self.setMinimumSize(800,560);self.restore_window()
        root=QtWidgets.QWidget(objectName="root");self.setCentralWidget(root);outer=QtWidgets.QVBoxLayout(root);outer.setContentsMargins(0,0,0,0);outer.setSpacing(0)
        header=QtWidgets.QFrame(objectName="header");h=QtWidgets.QHBoxLayout(header);h.setContentsMargins(16,9,16,9);h.setSpacing(10)
        import branding;banner=branding.logo_pixmap(36)
        if banner is not None:mark=QtWidgets.QLabel(objectName="logo");mark.setPixmap(banner);mark.setFixedSize(banner.deviceIndependentSize().toSize());mark.setStyleSheet("background:transparent");mark.setToolTip("Dynaspede")
        else:mark=QtWidgets.QLabel("VA",objectName="logo");mark.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter);mark.setFixedSize(38,38)
        h.addWidget(mark)
        brand=QtWidgets.QVBoxLayout();brand.setSpacing(0);brand.addWidget(QtWidgets.QLabel("VIBRATION DAS",objectName="brand"));h.addLayout(brand);h.addStretch()
        self.state=QtWidgets.QLabel("DISCONNECTED",objectName="state");h.addWidget(self.state)
        self.theme=QtWidgets.QComboBox();self.theme.addItems(["Light","Dark"]);self.theme.setToolTip("Appearance");h.addWidget(self.theme)
        self.connect_btn=QtWidgets.QPushButton("Connect",objectName="connect");self.disconnect_btn=QtWidgets.QPushButton("Disconnect");self.log_start=QtWidgets.QPushButton("● Start datalog",objectName="logstart");self.log_stop=QtWidgets.QPushButton("■ Stop datalog",objectName="logstop");self.log_state=QtWidgets.QLabel("",objectName="logstate");self.datalog_pending=False
        self.log_start.setToolTip("Start recording the enabled channels");self.log_stop.setToolTip("Stop recording")
        h.insertWidget(h.indexOf(self.state),self.log_state);h.insertWidget(h.indexOf(self.state),self.log_start);h.insertWidget(h.indexOf(self.state),self.log_stop)
        self.log_channels=QtWidgets.QPushButton("Channels…",objectName="logchannels");self.log_channels.setToolTip("Choose the channels to record");h.insertWidget(h.indexOf(self.log_start),self.log_channels)
        self.log_name=QtWidgets.QLineEdit();self.log_name.setObjectName("logname");self.log_name.setPlaceholderText("Datalog file name");self.log_name.setFixedWidth(190);self.log_name.setMaxLength(80);self.log_name.setClearButtonEnabled(True)
        self.log_name.setToolTip("Recording name. Empty: capture_date_time. An existing name gets _2, _3 …")
        h.insertWidget(h.indexOf(self.log_start),self.log_name);self.log_name.returnPressed.connect(self.log_start.click)
        self.log_channels.clicked.connect(self.recording_channels);self.log_start.clicked.connect(self.start_datalog);self.log_stop.clicked.connect(self.stop_datalog);h.addWidget(self.connect_btn);h.addWidget(self.disconnect_btn);outer.addWidget(header)
        self.connect_btn.clicked.connect(self.connect_source);self.disconnect_btn.clicked.connect(self.disconnect_source)
        self.nav=QtWidgets.QTabBar(objectName="nav");self.nav.setExpanding(False);self.nav.setUsesScrollButtons(True);self.nav.setIconSize(QtCore.QSize(16,16))
        for title,symbol in zip(self.PAGES,("wave","spectrum","sine","shock","settings","channels","health")):self.nav.addTab(self.nav_icon(symbol),title)
        outer.addWidget(self.nav)
        main=QtWidgets.QWidget();ml=QtWidgets.QVBoxLayout(main);ml.setContentsMargins(14,10,14,10);ml.setSpacing(8);outer.addWidget(main,1)
        # The top tabs already identify the workspace. Keep one compact control row.
        self.heading=QtWidgets.QLabel("Live monitor");self.heading.hide()
        self.graph_toolbar=QtWidgets.QFrame(objectName="graphToolbar");tb=QtWidgets.QHBoxLayout(self.graph_toolbar);tb.setContentsMargins(6,3,6,3);tb.setSpacing(6)
        self.toolbar_live=QtWidgets.QWidget();self.live_controls=QtWidgets.QHBoxLayout(self.toolbar_live);self.live_controls.setContentsMargins(0,0,0,0);self.live_controls.setSpacing(5)
        tb.addWidget(self.toolbar_live);tb.addStretch(1)
        self.spectrum_strip=QtWidgets.QToolButton();self.spectrum_strip.setText("Spectrum");self.spectrum_strip.setToolTip("FFT / PSD frequency range and scale");self.spectrum_strip.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        spectrum_menu=QtWidgets.QMenu(self.spectrum_strip);spectrum_form=QtWidgets.QWidget();sf=QtWidgets.QFormLayout(spectrum_form);sf.setContentsMargins(12,8,12,8);sf.setSpacing(6)
        self.range_low=self.spin(0,500000,0,1);self.range_high=self.spin(1,500000,10000,1)
        self.db=QtWidgets.QCheckBox("dB amplitude / power");self.logfreq=QtWidgets.QCheckBox("Log frequency");self.apply_range=QtWidgets.QPushButton("Apply")
        sf.addRow("From (Hz)",self.range_low);sf.addRow("To (Hz)",self.range_high);sf.addRow(self.db);sf.addRow(self.logfreq);sf.addRow(self.apply_range)
        sa=QtWidgets.QWidgetAction(spectrum_menu);sa.setDefaultWidget(spectrum_form);spectrum_menu.addAction(sa);self.spectrum_strip.setMenu(spectrum_menu);self.apply_range.clicked.connect(spectrum_menu.hide);tb.addWidget(self.spectrum_strip)
        self.status_details=QtWidgets.QToolButton();self.status_details.setText("Status");self.status_details.setToolTip("TCP simulator acquisition status");self.status_details.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        status_menu=QtWidgets.QMenu(self.status_details);status_form=QtWidgets.QWidget();sm=QtWidgets.QFormLayout(status_form);sm.setContentsMargins(12,8,12,8);self.metrics={}
        for name in ("Channels","Sample rate","Input rate","Blocks","Trigger sample"):
            lab=QtWidgets.QLabel("—");lab.setStyleSheet("font-weight:700");sm.addRow(name,lab);self.metrics[name]=lab
        sm.addRow("Source",QtWidgets.QLabel("TCP simulator"));ma=QtWidgets.QWidgetAction(status_menu);ma.setDefaultWidget(status_form);status_menu.addAction(ma);self.status_details.setMenu(status_menu);tb.addWidget(self.status_details)
        ml.addWidget(self.graph_toolbar)
        self.pages=QtWidgets.QStackedWidget();ml.addWidget(self.pages,1)
        self.setup_controls=[];self.make_live();self.make_random();self.make_sine();self.make_shock();self.make_setup();self.make_channels();self.make_diagnostics()
        self.note=QtWidgets.QLabel("Start the simulator, then click Connect.");self.note.setWordWrap(True);self.note.setStyleSheet("padding:3px 8px;font-size:13px");self.statusBar().addWidget(self.note,1)
        self.jki_summary=QtWidgets.QLabel()
        self.statusBar().addPermanentWidget(self.jki_summary)
        self.jki_summary.hide()
        self.jki_timer=QtCore.QTimer(self)
        self.jki_timer.timeout.connect(self.jki_status)
        self.jki_timer.start(500)
        self.timer=QtCore.QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(50)
        self.nav.currentChanged.connect(self.navigate);self.navigate(0);self.buttons(False)
        self.theme.currentTextChanged.connect(self.apply_theme);self.apply_range.clicked.connect(self.range_changed);self.db.toggled.connect(self.range_changed);self.logfreq.toggled.connect(self.range_changed)
        self.range_low.editingFinished.connect(self.range_changed);self.range_high.editingFinished.connect(self.range_changed)
        self.menus=DesktopMenus(self);self.apply_theme("Light");self.range_changed()
    def configure_font(self):
        app=QtWidgets.QApplication.instance()
        import os
        font_dir=pathlib.Path(os.environ.get("WINDIR",r"C:\Windows"))/"Fonts"
        if "Segoe UI" not in QtGui.QFontDatabase.families():
            for name in ("segoeui.ttf","segoeuib.ttf","segoeuisl.ttf","arial.ttf"):
                p=font_dir/name
                if p.is_file():QtGui.QFontDatabase.addApplicationFont(str(p))
        font=QtGui.QFont("Segoe UI",10);app.setFont(font);self.setFont(font)
    def nav_icon(self,symbol):
        pix=QtGui.QPixmap(20,20);pix.fill(QtCore.Qt.GlobalColor.transparent);p=QtGui.QPainter(pix);p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(QtGui.QPen(QtGui.QColor("#1769d2"),1.6,QtCore.Qt.PenStyle.SolidLine,QtCore.Qt.PenCapStyle.RoundCap,QtCore.Qt.PenJoinStyle.RoundJoin))
        points={"wave":[(2,10),(5,10),(7,3),(10,17),(13,5),(16,13),(18,10)],"sine":[(2,10),(5,4),(8,3),(11,10),(14,17),(17,15),(18,10)],"shock":[(2,16),(6,16),(8,2),(10,17),(13,8),(16,16),(18,16)],"health":[(2,10),(6,10),(8,6),(11,15),(14,4),(17,10),(18,10)]}
        if symbol in points:p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x,y) for x,y in points[symbol]]))
        elif symbol=="spectrum":
            for x,y in [(3,14),(7,8),(11,3),(15,11),(18,15)]:p.drawLine(x,18,x,y)
        elif symbol=="settings":
            for y,x in [(4,7),(10,14),(16,6)]:p.drawLine(2,y,18,y);p.drawEllipse(QtCore.QPointF(x,y),2,2)
        else:
            for y in (3,11):
                for x in (3,11):p.drawRoundedRect(QtCore.QRectF(x,y,6,6),1,1)
        p.end();return QtGui.QIcon(pix)
    def set_state(self,state):
        self.state.setText(state)
        bg,fg={"CONNECTED":("#dcf5e9","#087f68"),"CONNECTING":("#fff0c7","#865600"),"FAULT / STALE":("#fce1e1","#a4262c")}.get(state,("#dce4ed","#475569"))
        self.state.setStyleSheet(f"background:{bg};color:{fg};padding:6px 11px;border-radius:11px;font-weight:700")
    def apply_theme(self,theme):
        self.dark=theme=="Dark"
        bg,card,ink,muted,border,blue,soft,grid=("#101a28","#192739","#e0e9f4","#9aacc3","#304157","#70a9ff","#253c59","#2a3c50") if self.dark else ("#f0f3f8","#ffffff","#182b40","#64748b","#dce4ed","#1769d2","#eaf2ff","#e7edf4")
        self.setStyleSheet(f"""
        QWidget{{font-family:'Segoe UI';font-size:13px;color:{ink}}} QMainWindow,QWidget#root{{background:{bg}}}
        QFrame#header{{background:#12263e;border:0}} QLabel#brand{{color:white;font-size:19px;font-weight:700}} QLabel#subbrand{{color:#a9bdd3;font-size:10px}} QLabel#logo{{background:#1769d2;color:white;font-weight:700;font-size:18px;border-radius:7px}}
        QTabBar#nav{{background:{card};border-bottom:1px solid {border}}} QTabBar::tab{{background:{card};padding:10px 12px;color:{muted};border-bottom:3px solid transparent}} QTabBar::tab:selected{{background:{soft};color:{blue};border-bottom:3px solid {blue};font-weight:600}}
        QLabel#heading{{font-size:21px;font-weight:700}} QLabel#source{{color:{muted};font-size:11px;font-weight:600}}
        QFrame#card,QFrame#graphToolbar{{background:{card};border:1px solid {border};border-radius:7px}} QWidget#gridSurface,QWidget#gridViewport,QScrollArea#gridScroll{{background:{bg}}} QFrame#graphToolbar QComboBox,QFrame#graphToolbar QPushButton,QFrame#graphToolbar QToolButton{{min-height:24px;padding:2px 5px;border:1px solid {border};border-radius:4px;background:{card}}} QFrame#graphToolbar QToolButton::menu-indicator{{subcontrol-position:right center}}
        QGroupBox{{font-weight:600;border:1px solid {border};border-radius:7px;margin-top:12px;padding:9px;background:{card}}} QGroupBox::title{{subcontrol-origin:margin;left:10px;padding:0 5px}}
        QPushButton{{min-height:28px;padding:3px 10px;border:1px solid {border};border-radius:6px;background:{card};font-weight:600}} QPushButton:hover{{background:{soft};border-color:{blue}}}
        QPushButton:disabled{{background:{grid};color:{muted};border-color:{border}}} QPushButton#connect{{background:#1769d2;color:white;border:1px solid #1769d2}} QPushButton#logstart{{background:#c62828;color:white;border:1px solid #c62828}} QPushButton#logstart:disabled{{background:#7d4b4b;color:#d8c0c0;border:1px solid #7d4b4b}} QPushButton#logstop{{background:#ffffff;color:#c62828;border:1px solid #c62828}} QLabel#logstate{{color:#ffb4b4;font-weight:700;padding-right:6px}} QPushButton#connect:disabled{{background:#45586e;color:#a9bbcd;border:1px solid #65768a}}
        QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox{{min-height:26px;padding:3px 6px;border:1px solid {border};border-radius:5px;background:{card}}}
        QSpinBox,QDoubleSpinBox{{padding-right:22px}} QSpinBox::up-button,QDoubleSpinBox::up-button{{subcontrol-origin:border;subcontrol-position:top right;width:20px;border-left:1px solid {border};border-top-right-radius:5px;background:{grid}}}
        QSpinBox::down-button,QDoubleSpinBox::down-button{{subcontrol-origin:border;subcontrol-position:bottom right;width:20px;border-left:1px solid {border};border-bottom-right-radius:5px;background:{grid}}}
        QSpinBox::up-button:hover,QDoubleSpinBox::up-button:hover,QSpinBox::down-button:hover,QDoubleSpinBox::down-button:hover{{background:{soft}}}
        QSpinBox::up-arrow,QDoubleSpinBox::up-arrow{{image:url("{self.arrow('up',ink)}");width:9px;height:6px}} QSpinBox::down-arrow,QDoubleSpinBox::down-arrow{{image:url("{self.arrow('down',ink)}");width:9px;height:6px}}
        QComboBox{{padding-right:22px}} QComboBox::drop-down{{subcontrol-origin:border;subcontrol-position:center right;width:22px;border:0}} QComboBox::down-arrow{{image:url("{self.arrow('down',ink)}");width:9px;height:6px}}
        QTableWidget{{background:{card};alternate-background-color:{bg};gridline-color:{grid};border:1px solid {border};selection-background-color:{soft};selection-color:{ink}}}
        QHeaderView::section{{background:{grid};padding:6px;border:0;font-weight:600}} QSplitter::handle{{background:{border}}}
        QMenuBar,QMenu{{background:{card};color:{ink}}} QMenuBar::item:selected,QMenu::item:selected{{background:{soft};color:{blue}}} QCheckBox{{spacing:6px}} QStatusBar{{background:{card};border-top:1px solid {border}}} QScrollArea{{border:0;background:{bg}}}
        """)
        self.set_state(self.state.text())
        for p in self.plots:self.style_plot(p)
        self.selection_busy=True
        for i in range(self.table.rowCount()):
            if self.table.item(i,0):self.table.item(i,0).setForeground(self.color(i))
        self.selection_busy=False
        self.render_live();self.render_random();self.graphs.refresh_all()
        for item in self.empty_items.values():item.setColor(muted)
    def style_plot(self,p):
        fg="#b8cbe0" if self.dark else "#42566e";p.setBackground("#192739" if self.dark else "#ffffff")
        for k in ("bottom","left"):
            a=p.getAxis(k);a.setTextPen(fg);a.setPen("#536c84" if self.dark else "#a9b9ca");a.setTickFont(QtGui.QFont("Segoe UI",10))
            a.setLabel(text=a.labelText,units=a.labelUnits,color=fg,**{"font-size":"10pt"})
        title=p.plotItem.titleLabel;title.setText(title.text,color=fg,size="11pt")
        if p.plotItem.legend is not None:p.plotItem.legend.setLabelTextColor(fg)
    def arrow(self,direction,colour):
        """Small triangle PNG for spin boxes and combo boxes; Qt style sheets need an image file."""
        folder=pathlib.Path(tempfile.gettempdir())/"vibration-das-ui";folder.mkdir(exist_ok=True);path=folder/f"{direction}-{colour.lstrip('#')}.png"
        if not path.exists():
            pix=QtGui.QPixmap(9,6);pix.fill(QtCore.Qt.GlobalColor.transparent);p=QtGui.QPainter(pix);p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing);p.setBrush(QtGui.QColor(colour));p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(0,5.5),QtCore.QPointF(9,5.5),QtCore.QPointF(4.5,.5)] if direction=="up" else [QtCore.QPointF(0,.5),QtCore.QPointF(9,.5),QtCore.QPointF(4.5,5.5)]));p.end();pix.save(str(path))
        return path.as_posix()
    def restore_window(self):
        """Reopen at the last size and position, if they still fit on a screen."""
        try:
            g=QtCore.QSettings("Dynaspede","VibrationDAS").value("geometry")
            if g is not None:self.restoreGeometry(g)
        except Exception:pass
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"nav"):self.nav.setIconSize(QtCore.QSize(0,0) if self.width()<1000 else QtCore.QSize(16,16))
    def fade_in(self,widget):
        """Short fade when a page opens. The effect is removed afterwards so graphs paint at full speed."""
        if self.width()<=0 or getattr(self,"no_animation",False):return
        fx=QtWidgets.QGraphicsOpacityEffect(widget);fx.setOpacity(0.);widget.setGraphicsEffect(fx)
        a=QtCore.QPropertyAnimation(fx,b"opacity",widget);a.setDuration(140);a.setStartValue(0.);a.setEndValue(1.);a.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        a.finished.connect(lambda w=widget:w.setGraphicsEffect(None));a.start(QtCore.QAbstractAnimation.DeletionPolicy.DeleteWhenStopped);self.page_fade=a
    def navigate(self,i):
        if 0<=i<len(self.PAGES):
            if self.pages.currentIndex()!=i and self.isVisible():self.fade_in(self.pages)
            self.pages.setCurrentIndex(i);self.heading.setText(self.PAGES[i]);self.spectrum_strip.setVisible(i in (0,1));self.toolbar_live.setVisible(i==0);self.graph_toolbar.setVisible(i in (0,1))
            if 1<=i<=3:self.analysis.setCurrentIndex(i)
            self.redraw=True;self.render_pages()
    def page(self,scroll=False):
        p=QtWidgets.QWidget();l=QtWidgets.QVBoxLayout(p);l.setContentsMargins(0,2,0,0);l.setSpacing(8)
        if scroll:
            s=QtWidgets.QScrollArea();s.setWidgetResizable(True);s.setWidget(p);self.pages.addWidget(s)
        else:self.pages.addWidget(p)
        return l
    def plot(self,title,y,x,color):
        p=pg.PlotWidget(background="w",axisItems={"bottom":FormattedAxis(orientation="bottom"),"left":FormattedAxis(orientation="left")});p.setTitle(title,color="#182b40",size="11pt");p.setLabel("left",y);p.setLabel("bottom",x);p.showGrid(x=True,y=True,alpha=.16)
        p.setAcceptDrops(True);p.viewport().setAcceptDrops(True);p.viewport().installEventFilter(self)
        big=QtWidgets.QToolButton(p);big.setText("Enlarge");big.setToolTip("Open this graph in a large window");big.setCursor(QtCore.Qt.CursorShape.PointingHandCursor);big.setStyleSheet("background:#1769d2;color:white;border:0;border-radius:4px;padding:3px 8px;font-weight:600");big.hide()
        big.clicked.connect(lambda checked=False,p=p:self.enlarge(p));self.enlarge_buttons[p]=big;p.installEventFilter(self)
        self.plots.append(p);self.style_plot(p);self.graphs.register(p,title or 'grid');self.motion.attach(p);p.viewport().plot_ref=p;return p,p.plot(pen=pg.mkPen(color,width=1))
    def empty_plot(self,p,message):
        item=pg.TextItem(message,color="#64748b",anchor=(.5,.5));item.setFont(QtGui.QFont("Segoe UI",10));p.addItem(item,ignoreBounds=True)
        def position(*args):
            x,y=p.viewRange();item.setPos(sum(x)/2,sum(y)/2)
        p.sigRangeChanged.connect(position);position();self.empty_items[p]=item
    def table_widget(self,cols,kind=QtWidgets.QTableWidget):
        t=kind(0,len(cols));t.setHorizontalHeaderLabels(cols);t.verticalHeader().hide();t.setAlternatingRowColors(True);t.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        t.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch);t.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers);t.verticalHeader().setDefaultSectionSize(27);return t
    def make_live(self):
        l=self.page();bar=self.live_controls
        self.channel=QtWidgets.QComboBox();self.channel.addItem("CH001");self.channel.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);self.channel.setMinimumContentsLength(7);self.channel.setMaximumWidth(132);self.channel.setToolTip("Focused channel for peak cursor and export")
        self.layout_mode=QtWidgets.QComboBox();self.layout_mode.addItems(["Overlay","Grid"]);self.grid_size=QtWidgets.QComboBox();self.grid_size.addItems(["1","4","8","16"]);self.grid_size.setCurrentText("4")
        self.grid_domain=QtWidgets.QComboBox();self.grid_domain.addItems(["Time waveform","FFT"]);self.prev_page=QtWidgets.QPushButton("‹");self.next_page=QtWidgets.QPushButton("›");self.prev_page.setToolTip("Previous page");self.next_page.setToolTip("Next page");self.prev_page.setFixedWidth(27);self.next_page.setFixedWidth(27);self.page_label=QtWidgets.QLabel("1 / 1");self.page_label.setMinimumWidth(34)
        self.freeze=QtWidgets.QCheckBox("Freeze");self.export_btn=QtWidgets.QPushButton("Export CSV");self.autoscale=QtWidgets.QPushButton("Auto scale")
        self.channel.setToolTip("Focus channel");self.layout_mode.setToolTip("Overlay or tiled grid");self.grid_size.setToolTip("Plots per page");self.grid_domain.setToolTip("Grid domain")
        self.selection_label=QtWidgets.QLabel("0/0");self.selection_label.setToolTip("Selected / available channels")
        for w in (self.channel,self.layout_mode,self.grid_size,self.grid_domain,self.prev_page,self.page_label,self.next_page,self.selection_label,self.freeze):bar.addWidget(w)
        self.graph_actions=QtWidgets.QToolButton();self.graph_actions.setText("Graph");self.graph_actions.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup);am=QtWidgets.QMenu(self.graph_actions)
        a=am.addAction("Auto scale");a.triggered.connect(self.autoscale.click);self.autoscale.hide()
        self.export_action=am.addAction("Export FFT CSV…");self.export_action.triggered.connect(self.export_btn.click);self.export_btn.hide();self.export_btn.setParent(self.graph_actions);self.autoscale.setParent(self.graph_actions)
        self.shared_y=QtWidgets.QCheckBox("Shared Y")
        self.shared_y.setToolTip("Same Y range on every tile")
        self.shared_y.setChecked(False)
        self.shared_y.toggled.connect(self.render_live)
        self.graph_actions.setMenu(am);bar.addWidget(self.graph_actions)
        bar.addWidget(self.shared_y)
        from acceleration_units import GRAPH_UNITS
        self.graph_units=QtWidgets.QComboBox();self.graph_units.addItems(GRAPH_UNITS)
        self.graph_units.setToolTip("Graph units. dB applies to spectra; waveforms show m/s².")
        self.graph_units.currentIndexChanged.connect(self.graph_units_changed)
        bar.addWidget(QtWidgets.QLabel("Units"));bar.addWidget(self.graph_units)
        import live_filter
        self.filter_spec=live_filter.Spec();self.filter_dialog=None;self._fsos_key=None;self._fsos=None;self._gain_cache={};self._wave_cache={}
        self.filter_btn=QtWidgets.QPushButton("Filter: Off");self.filter_btn.setToolTip("Filter the graphs (display only)");self.filter_btn.clicked.connect(self.open_filter)
        bar.addWidget(self.filter_btn)
        self.hover_preview=QtWidgets.QCheckBox("Hover preview");self.hover_preview.setToolTip("Rest the pointer on a graph to see that channel's waveform and FFT")
        self.hover_popup=None;self.hover_pending=None;self.hover_timer=QtCore.QTimer(self);self.hover_timer.setSingleShot(True);self.hover_timer.setInterval(250);self.hover_timer.timeout.connect(self.hover_show)
        self.hover_preview.toggled.connect(lambda on:None if on else self.hover_close())
        bar.addWidget(self.hover_preview)
        sp=QtWidgets.QSplitter();self.live_splitter=sp;sp.setChildrenCollapsible(False);sp.setHandleWidth(7);l.addWidget(sp,1);self.view_stack=QtWidgets.QStackedWidget();self.view_stack.setMinimumWidth(260);sp.addWidget(self.view_stack)
        overlay_page=QtWidgets.QWidget();pl=QtWidgets.QVBoxLayout(overlay_page);pl.setContentsMargins(0,0,0,0);pl.setSpacing(8)
        self.wave,self.wave_line=self.plot("Time waveform","Amplitude","Time (ms)",self.COLORS[0]);self.spec,self.spec_line=self.plot("FFT peak amplitude","Amplitude","Frequency (Hz)",self.COLORS[2])
        self.trigger_marker=pg.InfiniteLine(angle=90,movable=False,pen=pg.mkPen("#c44949",width=1.5));self.wave.addItem(self.trigger_marker);self.trigger_marker.hide()
        self.cursor_line=pg.InfiniteLine(angle=90,movable=True,pen=pg.mkPen("#64748b",style=QtCore.Qt.PenStyle.DashLine));self.spec.addItem(self.cursor_line)
        pl.addWidget(self.wave,1);pl.addWidget(self.spec,1);self.view_stack.addWidget(overlay_page)
        scroll=QtWidgets.QScrollArea(objectName="gridScroll");self.grid_scroll=scroll;scroll.viewport().setObjectName("gridViewport");scroll.setWidgetResizable(True);self.grid_widget=QtWidgets.QWidget(objectName="gridSurface");self.grid_layout=QtWidgets.QGridLayout(self.grid_widget);self.grid_layout.setContentsMargins(0,0,0,0);self.grid_layout.setSpacing(8);scroll.setWidget(self.grid_widget);self.view_stack.addWidget(scroll)
        g=QtWidgets.QGroupBox("Channels / colour legend");gl=QtWidgets.QVBoxLayout(g);self.search=QtWidgets.QLineEdit();self.search.setPlaceholderText("Search channel or name");gl.addWidget(self.search)
        row=QtWidgets.QHBoxLayout();self.all_btn=QtWidgets.QPushButton("Select all");self.none_btn=QtWidgets.QPushButton("None");row.addWidget(self.all_btn);row.addWidget(self.none_btn);self.quick=QtWidgets.QComboBox();self.quick.addItems(["Quick…","First 4","First 8","First 16","Odd","Even"]);self.quick.setToolTip("Show a group of channels on the live graphs");self.quick.activated.connect(self.quick_select);row.addWidget(self.quick);gl.addLayout(row)
        self.all_btn.setToolTip("Select the channels shown");self.none_btn.setToolTip("Clear the channels shown")
        show_row=QtWidgets.QHBoxLayout();show_row.addWidget(QtWidgets.QLabel("Show"))
        self.channel_filter=QtWidgets.QComboBox();self.channel_filter.addItems(self.CHANNEL_FILTERS);self.channel_filter.setToolTip("Select all / None act on the channels shown")
        self.channel_filter.currentIndexChanged.connect(lambda *_:self.filter_channels());show_row.addWidget(self.channel_filter,1);gl.addLayout(show_row)
        from acceleration_units import OUTPUTS
        units_row=QtWidgets.QHBoxLayout()
        self.raw_accel=QtWidgets.QComboBox()
        self.raw_accel.addItems(["Unknown","g","m/s²"])
        self.raw_accel.setToolTip("Unit of channels marked raw")
        self.rms_output=QtWidgets.QComboBox()
        self.rms_output.addItems(OUTPUTS)
        self.rms_output.setToolTip("Unit of the RMS column")
        for title,control in (("Raw input",self.raw_accel),("RMS",self.rms_output)):
            units_row.addWidget(QtWidgets.QLabel(title))
            units_row.addWidget(control,1)
            control.currentIndexChanged.connect(self.update_rms_units)
        self.raw_accel.currentIndexChanged.connect(self.graph_units_changed)
        gl.addLayout(units_row)
        self.rms_hint=QtWidgets.QLabel("")
        self.rms_hint.setWordWrap(True);self.rms_hint.hide()
        gl.addWidget(self.rms_hint)
        self.table=self.table_widget(["Channel","RMS","Min","Max","Peak"],ChannelTableSource);drag_source(self.table);self.table.setToolTip("Tick, or drag onto a graph");self.table.setTextElideMode(QtCore.Qt.TextElideMode.ElideNone);self.table.setWordWrap(False);self.table.setHorizontalScrollMode(QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel)
        hdr=self.table.horizontalHeader();hdr.setMinimumSectionSize(58);hdr.setSectionResizeMode(0,QtWidgets.QHeaderView.ResizeMode.Interactive);self.table.setColumnWidth(0,142)
        for j in range(1,5):hdr.setSectionResizeMode(j,QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.channel_panel=g;g.setMinimumWidth(440);gl.setContentsMargins(8,8,8,8);gl.setSpacing(6);gl.addWidget(self.table);sp.addWidget(g);sp.setSizes([970,460]);sp.setStretchFactor(0,1);sp.setStretchFactor(1,0)
        sp.setToolTip("Drag the divider to resize the channel panel")
        bottom=QtWidgets.QHBoxLayout();self.cursor=QtWidgets.QCheckBox("Peak / FFT cursor");self.cursor.setChecked(True);self.cursor_value=QtWidgets.QLabel("—");bottom.addWidget(self.cursor);bottom.addWidget(self.cursor_value,1);l.addLayout(bottom)
        self.cursor.toggled.connect(self.cursor_line.setVisible);self.cursor_line.sigPositionChangeFinished.connect(self.cursor_moved);self.search.textChanged.connect(self.filter_channels)
        self.table.cellClicked.connect(lambda r,c:self.channel.setCurrentIndex(r));self.table.itemChanged.connect(self.selection_changed);self.all_btn.clicked.connect(lambda:self.set_all(True));self.none_btn.clicked.connect(lambda:self.set_all(False))
        self.layout_mode.currentTextChanged.connect(self.selection_changed);self.grid_size.currentTextChanged.connect(self.selection_changed);self.grid_domain.currentTextChanged.connect(self.selection_changed)
        self.prev_page.clicked.connect(lambda:self.change_page(-1));self.next_page.clicked.connect(lambda:self.change_page(1));self.channel.currentIndexChanged.connect(self.focus_changed)
        self.export_btn.clicked.connect(self.export);self.autoscale.clicked.connect(self.auto_scale)
        self.empty_plot(self.wave,"Connect and select channels");self.empty_plot(self.spec,"Waiting for waveform / FFT")
        self.update_page_controls()
    def plot_ids(self,focus,page):
        n=self.table.rowCount()
        if not 0<=focus<n:return []
        pages={1:("psd","frf","coherence"),2:("sine_plot","sine_phase"),3:("event_wave","srs")}[page]
        if self.nav.currentIndex()!=page and not any(w.source is getattr(self,k,None) for w in self.enlarged() for k in pages):return [focus]
        return [focus]+[i for i in self.selected() if i!=focus][:15]
    def set_legend(self,p,entries):
        legend=p.plotItem.legend;sig=tuple((id(line),name) for line,name in entries) if len(entries)>1 else ()
        if self.legends.get(p,())==sig:return
        self.legends[p]=sig
        if legend is None:
            if not sig:return
            legend=p.addLegend()
        legend.clear();legend.setColumnCount(4);legend.setVisible(bool(sig));self.graphs.items[p]["base_legend"]=bool(sig)
        if sig:
            for line,name in entries:legend.addItem(line,name)
    def overlay(self,p,main,ids,series,options=None,accel=False,**flags):
        """Draw one curve per channel: ids[0] on the main line, the rest on pooled lines."""
        pool=self.pools.setdefault(p,{});self.graphs.items[p]["dynamic"]=True
        for i in [i for i in pool if i not in ids[1:]]:
            line=pool.pop(i);p.removeItem(line);self.graphs.forget(p,line)
        entries=[]
        for n,i in enumerate(ids):
            if n and i not in pool:
                pool[i]=p.plot()
                if p is getattr(self,"event_wave",None):pool[i].setDownsampling(auto=True,method="peak")
            line=pool[i] if n else main
            line.setPen(pg.mkPen(self.color(i),width=1));x,y=series(i)
            kw=options(i) if options else {}
            self.graphs.data(p,line,x,y,f"CH{i+1:03d}",self.names[i],channel=i if accel else None,**flags,**kw);entries.append((line,f"CH{i+1:03d}"))
        if not ids:main.setData([],[]);self.graphs.forget(p,main)
        self.set_legend(p,entries)
    def side_page(self):
        """A page whose graphs have a channel list beside them to tick or drag from."""
        row=QtWidgets.QHBoxLayout();self.page().addLayout(row,1);inner=QtWidgets.QVBoxLayout();inner.setSpacing(8);row.addLayout(inner,1)
        panel=QtWidgets.QGroupBox("Channels");panel.setFixedWidth(190);l=QtWidgets.QVBoxLayout(panel);l.setContentsMargins(6,8,6,6);row.addWidget(panel)
        search=QtWidgets.QLineEdit();search.setPlaceholderText("Search");l.addWidget(search);items=ChannelList();drag_source(items);l.addWidget(items,1)
        hint=QtWidgets.QLabel("Tick, or drag onto a graph (up to 16).");hint.setWordWrap(True);l.addWidget(hint);none=QtWidgets.QPushButton("Clear");l.addWidget(none)
        none.clicked.connect(lambda:self.set_all(False));items.itemChanged.connect(self.list_changed)
        search.textChanged.connect(lambda text:[items.item(i).setHidden(text.casefold() not in items.item(i).text().casefold()) for i in range(items.count())])
        self.channel_lists.append(items);return inner
    def list_changed(self,item):
        if self.list_busy:return
        cell=self.table.item(item.listWidget().row(item),0)
        if cell is not None:cell.setCheckState(item.checkState())
    def sync_lists(self):
        self.list_busy=True;n=self.table.rowCount();ticked=set(self.selected())
        for items in self.channel_lists:
            if items.count()!=n:items.clear();items.addItems([""]*n)
            for i in range(n):
                cell=self.table.item(i,0)
                if cell is None:continue
                x=items.item(i);x.setFlags(x.flags()|QtCore.Qt.ItemFlag.ItemIsUserCheckable);x.setText(cell.text());x.setForeground(self.color(i));x.setCheckState(QtCore.Qt.CheckState.Checked if i in ticked else QtCore.Qt.CheckState.Unchecked)
        self.list_busy=False
    def enlarged(self):
        from enlarged_graph import EnlargedGraph
        return self.findChildren(EnlargedGraph)
    def enlarge(self,plot):
        from enlarged_graph import EnlargedGraph
        open_now=self.enlarged()
        for window in open_now:
            if window.source is plot:window.showNormal();window.raise_();window.activateWindow();return window
        window=EnlargedGraph(self,plot);area=self.screen().availableGeometry()
        w,h=int(area.width()*.6),int(area.height()*.6);step=36*(len(open_now)%8)
        window.resize(w,h);window.move(area.x()+(area.width()-w)//4+step,area.y()+(area.height()-h)//4+step);window.show()
        return window
    def eventFilter(self,obj,e):
        kind=e.type()
        plot=getattr(obj,"plot_ref",None)
        if plot is not None and hasattr(self,"motion"):
            if kind==QtCore.QEvent.Type.MouseMove and e.buttons()==QtCore.Qt.MouseButton.NoButton:self.motion.hover(plot,e.position().toPoint())
            elif kind in (QtCore.QEvent.Type.Leave,QtCore.QEvent.Type.MouseButtonPress):self.motion.hide_hover(plot)
            self.hover_event(plot,kind,e)
        big=getattr(self,"enlarge_buttons",{}).get(obj)
        if big is not None:
            if kind==QtCore.QEvent.Type.Enter:big.adjustSize();big.move(obj.width()-big.width()-8,6);big.show();big.raise_()
            elif kind==QtCore.QEvent.Type.Leave:big.hide()
        if kind in (QtCore.QEvent.Type.DragEnter,QtCore.QEvent.Type.DragMove,QtCore.QEvent.Type.Drop) and e.mimeData().hasFormat(CHANNEL_MIME):
            e.setDropAction(QtCore.Qt.DropAction.CopyAction);e.accept()
            if kind==QtCore.QEvent.Type.Drop:
                ids=[int(v) for v in bytes(e.mimeData().data(CHANNEL_MIME)).decode().split(",") if v]
                self.drop_channels(next((p for p in self.plots if p.viewport() is obj),None),ids)
            return True
        return super().eventFilter(obj,e)
    def hover_event(self,plot,kind,e):
        """Hover preview: after the pointer rests on a graph, show that channel's waveform and FFT; close when it leaves."""
        if not hasattr(self,"hover_preview"):return
        if kind==QtCore.QEvent.Type.MouseMove and e.buttons()==QtCore.Qt.MouseButton.NoButton:
            if not self.hover_preview.isChecked() or self.displayed is None:return
            found=self.motion.nearest(plot,e.position().toPoint());channel=None if found is None else self.motion.channel_of(found[0])
            if channel is None:self.hover_close();return
            pos=e.globalPosition().toPoint()
            if self.hover_popup is not None and self.hover_popup.isVisible():
                if channel!=self.hover_popup.channel:self.hover_popup.channel=channel;self.hover_popup.refresh()
                self.hover_popup.place(pos)
            else:self.hover_pending=(channel,pos);self.hover_timer.start()
        elif kind in (QtCore.QEvent.Type.Leave,QtCore.QEvent.Type.MouseButtonPress):self.hover_close()
    def hover_show(self):
        if self.hover_pending is None or not self.hover_preview.isChecked():return
        channel,pos=self.hover_pending
        if self.hover_popup is None:
            from hover_popup import HoverPopup
            self.hover_popup=HoverPopup(self)
        self.hover_popup.show_for(channel,pos)
    def hover_close(self):
        self.hover_timer.stop();self.hover_pending=None
        if self.hover_popup is not None:self.hover_popup.close_now()
    def drop_channels(self,plot,ids):
        """Add dropped channels to the graphs; on a grid tile they replace what the tile shows."""
        ids=[i for i in ids if 0<=i<self.table.rowCount()]
        if not ids or plot is None:return
        ticked=set(self.selected());slot=next((k for k,(p,line) in enumerate(self.grid_plots) if p is plot),None)
        if slot is None:ticked.update(ids)
        else:
            order=self.ordered();at=self.page_number*int(self.grid_size.currentText())+slot
            for n,c in enumerate(ids):
                k=min(at+n,len(order))
                if c in order:
                    j=order.index(c)
                    if k<len(order):order[j],order[k]=order[k],order[j]
                elif k<len(order):ticked.discard(order[k]);order[k]=c
                else:order.append(c)
                ticked.add(c)
            self.grid_order=order
        page=self.page_number;self.selection_busy=True
        for i in range(self.table.rowCount()):self.table.item(i,0).setCheckState(QtCore.Qt.CheckState.Checked if i in ticked else QtCore.Qt.CheckState.Unchecked)
        self.selection_busy=False;self.selection_changed()
        if slot is not None:self.page_number=page;self.update_page_controls();self.render_live()
        self.note.setText("Plotted "+", ".join(f"CH{i+1:03d}" for i in ids[:8])+("…" if len(ids)>8 else ""))
    def ordered(self):
        ticked=self.selected();first=[i for i in self.grid_order if i in ticked]
        return first+[i for i in ticked if i not in first]
    def flat_axis(self,plot,curves):
        """A nearly constant curve (for example a channel against itself) gets a readable axis."""
        values=np.concatenate([np.asarray(c,float)[np.isfinite(c)] for c in curves]) if curves else np.array([])
        if not values.size or self.graphs.config(plot)["y"]["auto"] is False:return
        lo,hi=float(values.min()),float(values.max());mid=(lo+hi)/2
        if hi-lo<1e-6*max(abs(mid),1e-12):plot.setYRange(mid-max(abs(mid)*.1,.05),mid+max(abs(mid)*.1,.05),padding=0);plot.getViewBox().enableAutoRange(y=False)
        else:plot.getViewBox().enableAutoRange(y=True)
    def render_pages(self):
        if not hasattr(self,"srs") or self.displayed is None:return
        page=self.pages.currentIndex()
        if page==0:self.render_live()
        elif page==1:self.render_random()
        elif page==2:self.render_sine()
        elif page==3:self.render_srs()
    def selected(self):
        return [i for i in range(self.table.rowCount()) if self.table.item(i,0) is not None and self.table.item(i,0).checkState()==QtCore.Qt.CheckState.Checked]
    def color(self,i):
        return QtGui.QColor.fromHsv((i*137+207)%360,190 if self.dark else 205,245 if self.dark else 185)
    def quick_select(self,i):
        n=self.table.rowCount();rule={1:lambda k:k<4,2:lambda k:k<8,3:lambda k:k<16,4:lambda k:k%2==0,5:lambda k:k%2==1}.get(i)
        if rule is None:return
        self.selection_busy=True
        for k in range(n):self.table.item(k,0).setCheckState(QtCore.Qt.CheckState.Checked if rule(k) else QtCore.Qt.CheckState.Unchecked)
        self.selection_busy=False;self.selection_changed();self.quick.setCurrentIndex(0)
    def recording_channels(self):
        """Quick enable / disable of the channels that the datalog records (same flag as Enable in Channel setup)."""
        rows=self.table.rowCount()
        if not rows:return
        d=QtWidgets.QDialog(self);d.setWindowTitle("Datalog channels");d.resize(380,560);l=QtWidgets.QVBoxLayout(d)
        l.addWidget(QtWidgets.QLabel("Channels to record:"))
        find=QtWidgets.QLineEdit();find.setPlaceholderText("Search channel or name");l.addWidget(find)
        lst=QtWidgets.QListWidget();l.addWidget(lst)
        for i in range(rows):
            it=QtWidgets.QListWidgetItem(f"CH{i+1:03d}  {self.config.item(i,1).text() if self.config.item(i,1) else ''}".strip());it.setFlags(it.flags()|QtCore.Qt.ItemFlag.ItemIsUserCheckable);it.setCheckState(self.config.item(i,6).checkState());lst.addItem(it)
        find.textChanged.connect(lambda t:[lst.item(i).setHidden(t.lower() not in lst.item(i).text().lower()) for i in range(rows)])
        b=QtWidgets.QHBoxLayout()
        for text,state in (("Enable all",QtCore.Qt.CheckState.Checked),("Disable all",QtCore.Qt.CheckState.Unchecked)):
            x=QtWidgets.QPushButton(text);x.clicked.connect(lambda _=False,st=state:[lst.item(i).setCheckState(st) for i in range(rows) if not lst.item(i).isHidden()]);b.addWidget(x)
        l.addLayout(b);bb=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok|QtWidgets.QDialogButtonBox.StandardButton.Cancel);bb.accepted.connect(d.accept);bb.rejected.connect(d.reject);l.addWidget(bb)
        if d.exec()!=QtWidgets.QDialog.DialogCode.Accepted:return
        if not any(lst.item(i).checkState()==QtCore.Qt.CheckState.Checked for i in range(rows)):
            QtWidgets.QMessageBox.warning(self,"Datalog channels","At least one channel must stay enabled.");return
        for i in range(rows):self.config.item(i,6).setCheckState(lst.item(i).checkState())
        self.note.setText(f"{sum(lst.item(i).checkState()==QtCore.Qt.CheckState.Checked for i in range(rows))} channels enabled for the datalog");self.filter_channels()
    def set_all(self,yes):
        self.selection_busy=True
        for i in range(self.table.rowCount()):
            if not self.table.isRowHidden(i):self.table.item(i,0).setCheckState(QtCore.Qt.CheckState.Checked if yes else QtCore.Qt.CheckState.Unchecked)
        self.selection_busy=False;self.selection_changed()
    def selection_changed(self,*args):
        if self.selection_busy:return
        ticked=bool(args) and isinstance(args[0],QtWidgets.QTableWidgetItem)
        if ticked and args[0].column()!=0:return
        if not ticked:self.page_number=0;self.motion.reset()   # layout, grid size, domain or bulk selection changed: start from a fresh view
        if self.worker:self.worker.plot_channels=tuple(self.selected())
        self.update_page_controls();self.render_pages()
    def focus_changed(self,*args):
        self.cursor_manual=False;self.render_live()
    def update_page_controls(self):
        ids=self.selected();grid=self.layout_mode.currentText()=="Grid";n=int(self.grid_size.currentText());pages=max(1,(len(ids)+n-1)//n);self.page_number=max(0,min(pages-1,self.page_number))
        self.grid_size.setEnabled(grid);self.grid_domain.setEnabled(grid);self.prev_page.setEnabled(grid and self.page_number>0);self.next_page.setEnabled(grid and self.page_number+1<pages)
        for w in (self.grid_size,self.grid_domain,self.prev_page,self.page_label,self.next_page):w.setVisible(grid)
        self.page_label.setText(f"{self.page_number+1}/{pages}");self.selection_label.setText(f"{len(ids)}/{self.table.rowCount()}")
        self.view_stack.setCurrentIndex(int(grid))
        self.sync_lists()
    def change_page(self,delta):
        self.page_number+=delta;self.motion.reset();self.update_page_controls();self.render_live()
    def rebuild_grid(self,n):
        if len(self.grid_plots)==n:return
        for p,line in self.grid_plots:
            self.grid_layout.removeWidget(p);self.enlarge_buttons.pop(p,None);self.plots.remove(p);self.graphs.unregister(p);self.motion.forget(p);p.deleteLater()
        # QGridLayout retains row/column properties after widgets are removed.
        for col in range(self.grid_layout.columnCount()):
            self.grid_layout.setColumnStretch(col,0);self.grid_layout.setColumnMinimumWidth(col,0)
        for row in range(self.grid_layout.rowCount()):
            self.grid_layout.setRowStretch(row,0);self.grid_layout.setRowMinimumHeight(row,0)
        self.grid_plots=[];cols={1:1,4:2,8:2,16:4}[n]
        for i in range(n):
            p,line=self.plot("","Amplitude","",self.COLORS[0]);self.graphs.set_key(p,f"Grid {i+1:02d}");p.setMinimumSize(175,142 if n==16 else 160);self.grid_layout.addWidget(p,i//cols,i%cols);self.grid_plots.append((p,line))
        for col in range(cols):self.grid_layout.setColumnStretch(col,1)
        for row in range((n+cols-1)//cols):self.grid_layout.setRowStretch(row,1)
        self.grid_layout.invalidate();self.grid_widget.updateGeometry();self.grid_layout.activate()
    def auto_scale(self,*args):
        self.shared_key=None;self.motion.reset()
        for p in self.plots:p.enableAutoRange()
        self.range_changed()
    def limits(self,hz=None):
        lo=float(self.range_low.value());hi=float(self.range_high.value())
        if hz is not None:
            hi=min(hi,float(hz[-1]))
            if self.logfreq.isChecked():lo=max(lo,float(hz[1]))
        elif self.logfreq.isChecked():lo=max(lo,1.)
        return lo,hi
    def spectrum_values(self,x,power=False):
        return (10 if power else 20)*np.log10(np.maximum(x,1e-30)) if self.db.isChecked() else x
    def graph_scale(self,i,kind):
        """(scale, decibel level, axis label) for the selected graph units, or None to show channel units."""
        from acceleration_units import graph_scale
        if not 0<=i<len(self.units):return None
        return graph_scale(self.units[i],self.raw_accel.currentText(),self.graph_units.currentIndex(),kind,self.db.isChecked())
    def display_values(self,channel,x,y,spectrum=False,power=False):
        """(values, is a dB level) as shown on the graphs: channel filter and graph units applied, source data untouched."""
        y=np.asarray(y)
        if spectrum:
            g=self.filter_gain(x,power,channel)
            if g is not None and len(g)==len(y):y=y*g
        s=self.graph_scale(channel,"psd" if power else "amp" if spectrum else "time")
        if s is None:return y,False
        return y*s[0],bool(s[1] and spectrum)
    def unit_label(self,i,kind):
        s=self.graph_scale(i,kind)
        if s is not None:label=s[2]
        elif kind=="time" or not self.db.isChecked():label=self.units[i]+("²/Hz" if kind=="psd" else "")
        else:label="dB re 1 unit²/Hz" if kind=="psd" else "dB re 1 unit"
        if s is None and self.graph_units.currentIndex():label+=" (no conversion)"
        return label+(f" · {self.filter_spec.summary()}" if self.filter_applies(i) else "")
    def filter_applies(self,i):
        s=self.filter_spec
        return s.kind!="Off" and (not s.channels or i in s.channels)
    def unit_hint(self):
        """Tell the user when the chosen graph units cannot be applied to some displayed channels."""
        if not self.graph_units.currentIndex():return ""
        bad=[i for i in (self.selected() or range(len(self.units))) if self.graph_scale(i,"time") is None]
        if not bad:return ""
        names=", ".join(f"CH{i+1:03d}" for i in bad[:4])+(" …" if len(bad)>4 else "")
        units=sorted({self.units[i] for i in bad if i<len(self.units)})
        return f"{names}: unit {'/'.join(units) or '?'} is not g or m/s², units not applied. Channel setup → Set unit / sensitivity…"
    # ---- display-only channel filter (see live_filter.py) ----
    def source_rate(self):
        return float(self.frame[0].fs) if self.frame is not None else None
    def open_filter(self):
        import live_filter
        if self.filter_dialog is None:self.filter_dialog=live_filter.FilterDialog(self)
        self.filter_dialog.load(self.filter_spec);self.filter_dialog.show();self.filter_dialog.raise_()
    def set_filter(self,spec):
        self.filter_spec=spec;self._fsos_key=None;self._gain_cache.clear();self._wave_cache.clear();self.motion.reset()
        active=spec.kind!="Off";self.filter_btn.setText("Filter: "+spec.summary()+(f" ({len(spec.channels)} ch)" if active and spec.channels else ""))
        self.filter_btn.setToolTip(("Applies to: "+spec.scope()) if active else "Filter the graphs (display only)")
        font=self.filter_btn.font();font.setBold(active);self.filter_btn.setFont(font)
        if self.filter_dialog is not None and not self.filter_dialog.isHidden():self.filter_dialog.load(spec)
        self.render_live();self.render_random();self.update_cursor();self.update_psd_cursor()
        for p in [self.wave,self.spec,self.psd]+[p for p,_ in self.grid_plots]:p.enableAutoRange(axis="y")
    def filter_sos(self,fs):
        import live_filter
        s=self.filter_spec
        if s.kind=="Off":return None
        key=(s,float(fs))
        if self._fsos_key!=key:
            self._wave_cache.clear();self._gain_cache.clear()
            try:self._fsos=live_filter.design(s,float(fs))
            except ValueError as exc:self._fsos=None;self.note.setText(f"Filter inactive: {exc}")
            self._fsos_key=key
        return self._fsos
    def view_wave(self,wave,i,fs):
        """One waveform row as displayed: filtered when a filter is active. Cached per displayed block."""
        sos=self.filter_sos(fs)
        if sos is None or not self.filter_applies(i):return wave[i]
        import live_filter
        if self._wave_cache.get("block") is not wave:self._wave_cache={"block":wave}
        if i not in self._wave_cache:self._wave_cache[i]=live_filter.apply(sos,wave[i])
        return self._wave_cache[i]
    def filter_gain(self,hz,power=False,channel=None):
        """Magnitude response applied to a displayed spectrum, or None when no filter applies to that channel."""
        if self.displayed is None or (channel is not None and not self.filter_applies(channel)):return None
        fs=float(self.displayed[0].fs);sos=self.filter_sos(fs)
        if sos is None:return None
        import live_filter
        hz=np.asarray(hz);key=(self._fsos_key,len(hz),float(hz[-1]) if len(hz) else 0.)
        g=self._gain_cache.get(key)
        if g is None:self._gain_cache={key:live_filter.gain(sos,hz,fs)};g=self._gain_cache[key]
        return g*g if power else g
    def axis_label(self,ids,kind,mixed="Mixed units — use grid for comparison"):
        labels={self.unit_label(i,kind) for i in ids}
        return next(iter(labels)) if len(labels)==1 else mixed
    def graph_units_changed(self,*args):
        self.shared_key=None;self.motion.reset()
        self.render_live();self.render_random();self.update_cursor();self.update_psd_cursor()
        hint=self.unit_hint()
        if hint:self.note.setText(hint)
        # Zoom levels set in the previous units are meaningless in the new ones.
        for p in [self.wave,self.spec,self.psd]+[p for p,_ in self.grid_plots]:p.enableAutoRange(axis="y")
    def reading(self,value,i,kind):
        """Text for one cursor value in the selected graph units."""
        s=self.graph_scale(i,kind)
        if s is None:
            text=f"{value:.5g} {self.units[i]}"+("²/Hz" if kind=="psd" else "")
            if self.db.isChecked() and kind!="time":text+=f" | {(10 if kind=='psd' else 20)*np.log10(max(abs(value),1e-30)):.2f} dB"
            return text
        v=value*s[0]
        if s[1]:return f"{(10 if kind=='psd' else 20)*np.log10(max(abs(v),1e-30)):.2f} {s[2]}"
        return f"{v:.5g} {s[2]}"
    def range_changed(self,*args):
        lo,hi=self.limits()
        if hi<=lo:
            if hasattr(self,"note"):self.note.setText("Frequency maximum must exceed minimum.")
            return
        self.spectrum_strip.setToolTip(f"FFT / PSD: {lo:g}–{hi:g} Hz | {'dB' if self.db.isChecked() else 'Linear amplitude'} | {'Log frequency' if self.logfreq.isChecked() else 'Linear frequency'}")
        self.motion.reset()   # the frequency range and dB switch must win over an earlier mouse zoom
        self.render_live();self.render_random()
        if self.displayed is None:
            for p in (self.spec,self.psd):
                p.setLogMode(x=self.logfreq.isChecked(),y=False);p.setXRange(*(np.log10([lo,hi]) if self.logfreq.isChecked() else (lo,hi)),padding=0)
    def set_spectrum_range(self,p,hz):
        lo,hi=self.limits(hz)
        p.setLogMode(x=self.logfreq.isChecked(),y=False)
        if hi>lo:
            a,b=np.log10([lo,hi]) if self.logfreq.isChecked() else (lo,hi);self.motion.set_x(p,float(a),float(b))
    def cursor_moved(self,*args):
        self.cursor_manual=True;self.update_cursor()
    def jki_waveform(self, monitor, f, result):
        # Keep native message boundaries for time plots and block statistics.
        # The FFT, recorder and export continue to use contiguous analysis frames.
        with monitor.lock:
            x=monitor.previous
            rate=monitor.nominal
        if x is None or len(x)!=len(f.data) or rate!=f.fs:
            return f.data,result
        cal=self.worker.calibration
        if cal:
            gain,offset=np.asarray(cal[:len(x)],dtype=np.float32).T
            if np.any(gain!=1) or np.any(offset!=0):
                x=x*gain[:,None]+offset[:,None]
        low=x.min(axis=1)
        high=x.max(axis=1)
        rms=np.sqrt(np.mean(x.astype(float)**2,axis=1))
        stats=[dict(rms=v,minimum=l,maximum=h,peak=max(abs(l),abs(h))) for v,l,h in zip(rms,low,high)]
        return x,dict(result,stats=stats)

    def render_live(self):
        if self.displayed is None:return
        f,r,tr,*_=self.displayed;ids=self.selected();wave=getattr(self,"message_wave",None)
        if wave is None:wave=f.data
        t=np.arange(wave.shape[1])*1000/f.fs;hz=r["frequency"];a=r["amplitude"]
        if self.win_key!=(len(t),f.fs):self.win_key=(len(t),f.fs);self.motion.reset()   # new time window: forget the old zoom
        c=self.channel.currentIndex();c=c if c in ids else (ids[0] if ids else -1)
        units={self.units[i] for i in ids};unit=next(iter(units)) if len(units)==1 else "Mixed units — use grid for comparison"
        self.wave.setLabel("left",self.axis_label(ids,"time") if ids else "Amplitude");self.spec.setLabel("left",self.axis_label(ids,"amp") if ids else "Amplitude");self.graphs.base_labels(self.wave);self.graphs.base_labels(self.spec)
        self.empty_items[self.wave].setVisible(not ids);self.empty_items[self.spec].setVisible(not ids or a is None)
        if self.layout_mode.currentText()=="Overlay":
            for i in list(self.extra_curves):
                if i not in ids or i==c:
                    p,q=self.extra_curves.pop(i);self.wave.removeItem(p);self.spec.removeItem(q);self.graphs.forget(self.wave,p);self.graphs.forget(self.spec,q)
            for i in ids:
                if i==c:p,q=self.wave_line,self.spec_line
                else:
                    if i not in self.extra_curves:self.extra_curves[i]=(self.wave.plot(),self.spec.plot())
                    p,q=self.extra_curves[i]
                pen=pg.mkPen(self.color(i),width=1);p.setPen(pen);q.setPen(pen)
                # Peak-preserving display reduction only. Cursor and CSV retain full-resolution spectrum.
                tx,y=self.reduce_display(t,self.view_wave(wave,i,f.fs));self.graphs.data(self.wave,p,tx,y,f'CH{i+1:03d}',self.names[i],channel=i)
                if a is not None:self.graphs.data(self.spec,q,hz,a[i],f'CH{i+1:03d}',self.names[i],spectrum=True,channel=i)
                else:q.setData([],[]);self.graphs.forget(self.spec,q)
            if c<0:self.wave_line.setData([],[]);self.spec_line.setData([],[]);self.graphs.forget(self.wave,self.wave_line);self.graphs.forget(self.spec,self.spec_line)
            if tr is not None and f.first<=tr<f.first+f.data.shape[1]:self.trigger_marker.setValue((tr-f.first)*1000/f.fs);self.trigger_marker.show()
            else:self.trigger_marker.hide()
            self.motion.set_x(self.wave,0,len(t)*1000/f.fs)
            self.set_spectrum_range(self.spec,hz)
        else:
            n=int(self.grid_size.currentText());self.rebuild_grid(n);chunk=self.ordered()[self.page_number*n:(self.page_number+1)*n];fft=self.grid_domain.currentText()=="FFT"
            common=not fft and bool(chunk) and len(units)==1 and self.shared_y.isChecked()
            self.shared_y.setEnabled(not fft and len(units)<=1)
            if common:
                key=(getattr(f,"run",None),tuple(ids),unit,self.graph_units.currentIndex(),self.raw_accel.currentIndex(),self.filter_spec)
                converted=self.graph_scale(ids[0],"time")
                shown=chunk if self.filter_spec.kind!="Off" else ids
                peak=max(float(np.max(np.abs(self.view_wave(wave,i,f.fs)))) for i in shown)*(converted[0] if converted else 1.)
                if getattr(self,"shared_key",None)!=key:
                    self.shared_peak=0.
                    self.shared_key=key
                if peak>self.shared_peak:
                    decade=10**np.floor(np.log10(peak))
                    self.shared_peak=np.ceil(peak*1.05/decade*2)*decade/2
            for k,(p,line) in enumerate(self.grid_plots):
                if k>=len(chunk):p.setTitle("No selected channel");line.setData([],[]);self.graphs.forget(p,line);continue
                i=chunk[k];self.graphs.set_key(p,f"Grid {self.grid_domain.currentText()} {k+1:02d}");p.setTitle(f"CH{i+1:03d} · {self.names[i]}" if self.names[i]!=f"CH{i+1:03d}" else f"CH{i+1:03d}",color="#b8cbe0" if self.dark else "#42566e",size="10pt")
                line.setPen(pg.mkPen(self.color(i),width=1));p.setLabel("bottom","Frequency (Hz)" if fft else "Time (ms)");p.setLabel("left",self.unit_label(i,"amp" if fft else "time"));self.graphs.base_labels(p);self.graphs.items[p]["base_title"]=p.plotItem.titleLabel.text
                axis=self.graphs.config(p)["y"]
                if common and self.shared_peak and axis["auto"] and axis["mode"] in ("Default","Linear"):
                    p.setYRange(-self.shared_peak,self.shared_peak,padding=0)
                    p.shared_range=True
                elif getattr(p,"shared_range",False):
                    p.enableAutoRange(axis="y")
                    p.shared_range=False
                if fft:
                    self.set_spectrum_range(p,hz)
                    if a is not None:self.graphs.data(p,line,hz,a[i],f"CH{i+1:03d}",self.names[i],spectrum=True,channel=i)
                    else:line.setData([],[]);self.graphs.forget(p,line)
                else:
                    p.setLogMode(x=False,y=False);self.motion.set_x(p,0,len(t)*1000/f.fs);tx,y=self.reduce_display(t,self.view_wave(wave,i,f.fs));self.graphs.data(p,line,tx,y,f"CH{i+1:03d}",self.names[i],channel=i)
        if self.cursor.isChecked() and a is not None and c>=0:
            if not self.cursor_manual:
                log=self.spec.plotItem.ctrl.logXCheck.isChecked();lo,hi=self.spec.viewRange()[0];lo,hi=(10**lo,10**hi) if log else (lo,hi);mask=np.flatnonzero((hz>=lo)&(hz<=hi))
                if len(mask):
                    g=self.filter_gain(hz,False,c);k=mask[np.argmax(a[c,mask]*(g[mask] if g is not None else 1.))];x=hz[k];self.cursor_line.setValue(np.log10(max(x,1e-30)) if log else x)
            self.update_cursor()
        else:self.cursor_value.setText("—")
        self.smooth_live_y()
        self.graphs.refresh_all()
        if self.hover_popup is not None and self.hover_popup.isVisible():self.hover_popup.refresh()
    def smooth_live_y(self):
        """Calm Y auto-range on the live plots (grows at once, relaxes slowly); the user's own zoom is left alone."""
        base=(self.graph_units.currentIndex(),self.raw_accel.currentIndex(),self.filter_spec,self.db.isChecked(),self.layout_mode.currentText(),self.grid_domain.currentText())
        for p in [self.wave,self.spec]+[q for q,_ in self.grid_plots]:
            if p.isVisible() and p in self.graphs.items:
                self.motion.smooth_y(p,(base,tuple(r["key"] for r in self.graphs.items[p]["curves"].values())))
    @staticmethod
    def reduce_display(t,y):
        # Keep full resolution for ordinary blocks and exact extrema for larger ones.
        if len(y)<=8192:return t,y
        stride=int(np.ceil(len(y)/4096));n=len(y)//stride;v=y[:n*stride].reshape(n,stride)
        a=np.argmin(v,axis=1)+np.arange(n)*stride;b=np.argmax(v,axis=1)+np.arange(n)*stride
        idx=np.column_stack((np.minimum(a,b),np.maximum(a,b))).ravel();idx=np.r_[idx,np.arange(n*stride,len(y))]
        return t[idx],y[idx]
    def render_random(self,*args):
        if self.displayed is None:return
        f,r,*_=self.displayed;rc=self.random_channel.currentIndex();hz=r["frequency"]
        if not 0<=rc<f.data.shape[0]:return
        ids=self.plot_ids(rc,1)
        if not ids:return
        if r["psd"] is not None:
            self.overlay(self.psd,self.psd_line,ids,lambda i:(hz,r["psd"][i]),accel=True,spectrum=True,power=True);self.psd.setLabel("left",self.axis_label(ids,"psd","Mixed units"));self.graphs.base_labels(self.psd);self.empty_items[self.psd].hide();self.set_spectrum_range(self.psd,hz)
        from offline_random import live_product
        name=self.random_product.currentText()
        results={}
        for i in ids:
            if name=="Octave RMS" and self.nav.currentIndex()!=1:break
            try:one=live_product(f,r,i,name,int(self.live_octave.currentText()),self.dll)
            except (ValueError,RuntimeError):one=None
            if one is not None:results[i]=one
        if rc in results:
            xlabel,ylabel=results[rc][2:];self.frf.setTitle(name);self.frf.setLabel("bottom",xlabel);self.frf.setLabel("left",ylabel);self.graphs.base_labels(self.frf);self.graphs.items[self.frf]["base_title"]=name
            self.overlay(self.frf,self.frf_line,[i for i in ids if i in results],lambda i:results[i][:2]);self.empty_items[self.frf].hide();self.flat_axis(self.frf,[results[i][1] for i in ids if i in results])
        else:
            self.overlay(self.frf,self.frf_line,[],None);self.empty_items[self.frf].show()
        averaged=bool(self.worker) and self.worker.averages>=2
        if r.get("cross") is not None and averaged:
            self.overlay(self.coherence,self.coherence_line,ids,lambda i:(hz,r["cross"]["bins"][i]["coherence"]));self.empty_items[self.coherence].hide()
        else:
            self.overlay(self.coherence,self.coherence_line,[],None);self.empty_items[self.coherence].setText("Reference signal required" if averaged else "Set Averages to 2 or more (8 recommended)");self.empty_items[self.coherence].show()
        wait="Peak hold has no FRF or coherence" if self.worker and self.worker.mode==2 else r.get("mode_error") or "Waiting for FRF results"
        self.empty_items[self.frf].setText(wait)
        self.graphs.refresh_all();self.update_psd_cursor()
    def make_random(self):
        l=self.side_page();self.random_note=QtWidgets.QLabel("FRF and coherence use the reference channel set in Acquisition setup.");self.random_note.setWordWrap(True);l.addWidget(self.random_note)
        self.random_channel=QtWidgets.QComboBox();self.random_channel.addItem("CH001");controls=QtWidgets.QHBoxLayout();controls.addWidget(self.random_channel);self.random_product=QtWidgets.QComboBox();self.random_product.addItems(["FRF H1 magnitude","FRF H2 magnitude","CSD magnitude","CSD real","CSD imaginary","FRF phase","Spectrum real","Spectrum imaginary","Auto correlation","Cross correlation","Octave RMS","Integration (block)","Differentiation (block)","Nyquist"]);controls.addWidget(self.random_product,1);self.live_octave=QtWidgets.QComboBox();self.live_octave.addItems(["1","3","6","12","24"]);self.live_octave.setCurrentText("3");controls.addWidget(self.live_octave);l.addLayout(controls);self.random_product.currentTextChanged.connect(self.render_random);self.live_octave.currentTextChanged.connect(self.render_random)
        self.psd,self.psd_line=self.plot("Power spectral density","Amplitude²/Hz","Frequency (Hz)",self.COLORS[0]);self.frf,self.frf_line=self.plot("H1 transfer magnitude","Magnitude","Frequency (Hz)",self.COLORS[2]);self.coherence,self.coherence_line=self.plot("Coherence","0 – 1","Frequency (Hz)",self.COLORS[3])
        l.addWidget(self.psd,1);row=QtWidgets.QHBoxLayout();row.addWidget(self.frf,1);row.addWidget(self.coherence,1);l.addLayout(row,1);self.coherence.setYRange(0,1.05,padding=0)
        self.empty_plot(self.psd,'Connect to receive PSD');self.empty_plot(self.frf,'Connect to receive FRF');self.empty_plot(self.coherence,'Reference signal required');self.random_channel.currentIndexChanged.connect(self.psd_focus)
        self.psd_cursor=pg.InfiniteLine(angle=90,movable=True,pen=pg.mkPen("#64748b",style=QtCore.Qt.PenStyle.DashLine));self.psd.addItem(self.psd_cursor);self.psd_cursor.sigPositionChangeFinished.connect(self.psd_cursor_moved)
        bottom=QtWidgets.QHBoxLayout();self.psd_cursor_enabled=QtWidgets.QCheckBox("Peak / PSD cursor");self.psd_cursor_enabled.setChecked(True);self.psd_readout=QtWidgets.QLabel("—");bottom.addWidget(self.psd_cursor_enabled);bottom.addWidget(self.psd_readout,1);l.addLayout(bottom);self.psd_cursor_enabled.toggled.connect(self.psd_cursor.setVisible)
    def psd_focus(self,*args):
        self.psd_manual=False;self.render_random()
    def psd_cursor_moved(self,*args):
        self.psd_manual=True;self.update_psd_cursor()
    def update_psd_cursor(self):
        if self.displayed is None or not self.psd_cursor_enabled.isChecked():return
        f,r,*_=self.displayed;c=self.random_channel.currentIndex();hz=r["frequency"]
        if r["psd"] is None or not 0<=c<f.data.shape[0]:return
        v=r["psd"][c];g=self.filter_gain(hz,True,c)
        if g is not None:v=v*g
        log=self.psd.plotItem.ctrl.logXCheck.isChecked()
        if not self.psd_manual:
            a,b=self.psd.viewRange()[0];a,b=(10**a,10**b) if log else (a,b);mask=np.flatnonzero((hz>=a)&(hz<=b))
            if len(mask):self.psd_cursor.setValue(np.log10(max(hz[mask[np.argmax(v[mask])]],1e-30)) if log else hz[mask[np.argmax(v[mask])]])
        x=10**self.psd_cursor.value() if log else self.psd_cursor.value();k=int(np.argmin(np.abs(hz-x)));self.psd_readout.setText(f"CH{c+1:03d}  •  {hz[k]:,.2f} Hz  |  "+self.reading(v[k],c,"psd"))
    def make_sine(self):
        l=self.side_page();self.sine_note=QtWidgets.QLabel("Tracks every channel against the reference channel.");self.sine_note.setWordWrap(True);l.addWidget(self.sine_note)
        self.sine_channel=QtWidgets.QComboBox();self.sine_channel.addItem("CH001");l.addWidget(self.sine_channel);self.sine_channel.currentIndexChanged.connect(self.request_redraw)
        self.sine_plot,self.sine_line=self.plot("Fundamental peak amplitude vs tracked frequency","Amplitude","Frequency (Hz)",self.COLORS[0]);self.sine_phase,self.sine_phase_line=self.plot("Relative phase","Degrees","Frequency (Hz)",self.COLORS[1])
        l.addWidget(self.sine_plot,1);l.addWidget(self.sine_phase,1);self.sine_values=QtWidgets.QLabel("No valid tracking result");l.addWidget(self.sine_values)
        b=QtWidgets.QPushButton("Save tracked response CSV");b.clicked.connect(self.save_sine);l.addWidget(b)
        self.empty_plot(self.sine_plot,'Connect to start tracking');self.empty_plot(self.sine_phase,'Waiting for valid reference')
    def request_redraw(self,*args):self.redraw=True
    def render_sine(self):
        k=self.sine_channel.currentIndex();ids=self.plot_ids(k,2)
        if not self.sine_history or not ids:return
        self.empty_items[self.sine_plot].hide();self.empty_items[self.sine_phase].hide()
        hz=np.array([a for a,b in self.sine_history])
        # Markers cost time with many curves; keep them for one channel or a stationary tone.
        marks=len(ids)==1 or np.ptp(hz)<5
        options=lambda i:dict(symbol="o" if marks else None,symbolSize=3,symbolBrush=self.color(i),symbolPen=None)
        self.overlay(self.sine_plot,self.sine_line,ids,lambda i:(hz,np.array([b[i]["fundamental_peak"] for a,b in self.sine_history])),options)
        self.overlay(self.sine_phase,self.sine_phase_line,ids,lambda i:(hz,np.degrees([b[i]["phase_rad"] for a,b in self.sine_history])),options)
    def save_sine(self):
        if not self.sine_history:self.note.setText("No valid tracked response");return
        path,_=QtWidgets.QFileDialog.getSaveFileName(self,"Tracked response","sine.csv","CSV (*.csv)")
        if path:
            try:
                with open(path,"w",newline="",encoding="utf-8") as f:
                    wr=csv.writer(f);fields=self.sine_history[0][1].dtype.names;wr.writerow(["frequency_hz","channel",*fields])
                    for hz,rows in self.sine_history:
                        for i,row in enumerate(rows):wr.writerow([hz,i+1,*[row[k] for k in fields]])
                self.note.setText("Displayed tracked response exported (latest 2000 windows)")
            except OSError as e:self.note.setText(str(e))
    def make_shock(self):
        l=self.side_page();self.shock_note=QtWidgets.QLabel("Captures from the trigger onward (no pre-trigger).");self.shock_note.setWordWrap(True);l.addWidget(self.shock_note)
        self.event_wave,self.event_wave_line=self.plot("Triggered event waveform","Acceleration","Time after trigger (s)",self.COLORS[0]);self.event_wave_line.setDownsampling(auto=True,method="peak");self.srs,self.srs_line=self.plot("Shock response spectrum — absolute acceleration","Amplitude","Natural frequency (Hz)",self.COLORS[2])
        self.srs_residual=self.srs.plot(pen=pg.mkPen(self.COLORS[1],width=1));self.srs_last=None;self.srs_band_curves=[];self.srs.addLegend();self.srs.plotItem.legend.addItem(self.srs_line,"Primary maximax");self.srs.plotItem.legend.addItem(self.srs_residual,"Residual maximax");self.graphs.items[self.srs]["base_legend"]=True
        self.srs.setLogMode(x=True,y=False);l.addWidget(self.event_wave,1);l.addWidget(self.srs,1);self.shock_values=QtWidgets.QLabel("Awaiting trigger");l.addWidget(self.shock_values)
        controls=QtWidgets.QHBoxLayout();now=QtWidgets.QPushButton("Capture now");now.clicked.connect(self.capture_now);controls.addWidget(now);self.srs_component=QtWidgets.QComboBox();self.srs_component.addItems(["Primary + residual maximax","primary_positive","primary_negative","primary_maximax","residual_positive","residual_negative","residual_maximax","positive","negative","maximax"]);controls.addWidget(self.srs_component,1);self.srs_component.currentTextChanged.connect(self.render_srs);b=QtWidgets.QPushButton("Reference / tolerance CSV");b.clicked.connect(self.load_srs_band);controls.addWidget(b);l.addLayout(controls)
        self.empty_plot(self.event_wave,'Waiting for a trigger');self.empty_plot(self.srs,'Waiting for triggered event')
    def capture_now(self):
        if self.worker and self.worker.isRunning():self.worker.manual_srs.set()
        else:self.note.setText("Connect first.")
    def load_srs_band(self):
        path,_=QtWidgets.QFileDialog.getOpenFileName(self,"Hz, reference, lower, upper","","CSV (*.csv)")
        if path:
            try:
                a=np.loadtxt(path,delimiter=",",skiprows=1,ndmin=2)
                if a.shape[1]!=4 or not np.isfinite(a).all() or np.any(a[:,0]<=0) or np.any(np.diff(a[:,0])<=0) or np.any(a[:,2]>a[:,3]):raise ValueError("Invalid reference/tolerance file")
                for line in self.srs_band_curves:self.srs.removeItem(line);self.graphs.forget(self.srs,line)
                self.srs_band_curves=[]
                for i,label in enumerate(("Reference","Lower tolerance","Upper tolerance"),1):
                    line=self.srs.plot(pen=pg.mkPen("#94a3b8",width=1,style=QtCore.Qt.PenStyle.DashLine),name=label);self.graphs.data(self.srs,line,a[:,0],a[:,i],label,label);self.srs_band_curves.append(line)
            except (ValueError,OSError) as exc:self.note.setText(str(exc))
    def render_srs(self,*args):
        if self.srs_last is None:return
        f,i,hz,bins,raw=self.srs_last;k=self.srs_component.currentText();pair=k=="Primary + residual maximax";key="primary_maximax" if pair else k
        every,waves,ref,chans=self.srs_extra
        ids=[c for c in self.plot_ids(ref,3) if c in chans] if every is not None else []
        self.shock_values.setText(f"{'FINAL' if i.state==2 else 'PRELIMINARY'} | Trigger {i.trigger_sample:,} | Samples {i.accepted_samples:,}" + f" | SRS for {len(chans)} channel(s)")
        if len(ids)>1:
            if waves is not None:self.overlay(self.event_wave,self.event_wave_line,ids,lambda c:(np.arange(waves.shape[1])/f.fs,waves[chans.index(c)]))
            self.srs_residual.setData([],[]);self.graphs.forget(self.srs,self.srs_residual)
            self.overlay(self.srs,self.srs_line,ids,lambda c:(hz,every[chans.index(c)][key]))
            self.set_legend(self.srs,[(self.srs_line,f"CH{ids[0]+1:03d}")]+[(self.pools[self.srs][c],f"CH{c+1:03d}") for c in ids[1:]]+list(zip(self.srs_band_curves,("Reference","Lower tolerance","Upper tolerance"))))
            return
        for p in (self.event_wave,self.srs):
            for c,line in list(self.pools.get(p,{}).items()):p.removeItem(line);self.graphs.forget(p,line);del self.pools[p][c]
            self.legends.pop(p,None)
        if self.event_wave.plotItem.legend is not None:self.event_wave.plotItem.legend.setVisible(False)
        self.srs_line.setPen(pg.mkPen(self.COLORS[2],width=1));self.event_wave_line.setPen(pg.mkPen(self.COLORS[0],width=1))
        self.graphs.data(self.event_wave,self.event_wave_line,np.arange(len(raw))/f.fs,raw,"event","Triggered waveform")
        self.graphs.data(self.srs,self.srs_line,hz,bins[key],key,key.replace("_"," ").title());self.srs_residual.setVisible(pair)
        if pair:self.graphs.data(self.srs,self.srs_residual,hz,bins["residual_maximax"],"residual","Residual maximax")
        else:self.srs_residual.setData([],[]);self.graphs.forget(self.srs,self.srs_residual)
        legend=self.srs.plotItem.legend
        if legend is not None:
            legend.setVisible(True);legend.setColumnCount(1);legend.clear();legend.addItem(self.srs_line,key.replace("_"," ").title())
            if pair:legend.addItem(self.srs_residual,"Residual maximax")
            for line,label in zip(self.srs_band_curves,("Reference","Lower tolerance","Upper tolerance")):legend.addItem(line,label)
    def spin(self,lo,hi,value,decimals=0):
        s=QtWidgets.QDoubleSpinBox() if decimals else QtWidgets.QSpinBox();s.setRange(lo,hi)
        if decimals:s.setDecimals(decimals)
        s.setValue(value);return s
    def make_setup(self):
        l=self.page(scroll=True);g=QtWidgets.QGroupBox("Source connection");form=QtWidgets.QFormLayout(g);self.host=QtWidgets.QLineEdit("127.0.0.1");self.port=self.spin(1,65535,5501);self.reliable=QtWidgets.QCheckBox("Acknowledged TCP replay (matching sender required)")
        self.transport=QtWidgets.QComboBox();self.transport.addItems(["TCP VIB1","Network Streams","JKI Waveforms","NI-DAQmx","JKI SGL"]);self.ns_port=self.spin(0,65535,0);self.ns_data=QtWidgets.QLineEdit("data/writer");self.ns_ack=QtWidgets.QLineEdit("ack/reader");self.jki_local=QtWidgets.QLineEdit("PC");self.jki_remote=QtWidgets.QLineEdit("RT")
        form.addRow("Transport",self.transport);form.addRow("Source IP",self.host);form.addRow("TCP port",self.port);form.addRow("Reliable TCP",self.reliable);form.addRow("NS port (0=locator)",self.ns_port);form.addRow("NS waveform writer URL",self.ns_data);form.addRow("NS ACK reader URL",self.ns_ack);form.addRow("JKI local name",self.jki_local);form.addRow("JKI remote name",self.jki_remote);l.addWidget(g)
        self.transport.currentTextChanged.connect(self.transport_changed)
        g=QtWidgets.QGroupBox("Analysis configuration");f=QtWidgets.QFormLayout(g);self.analysis=QtWidgets.QComboBox();self.analysis.addItems(["Live / FFT","Random / FRF","Swept sine","Transient / SRS"])
        self.fft=QtWidgets.QComboBox();self.fft.addItems(["512","1024","2048","4096","8192","16384","32768"]);self.fft.setCurrentText("2048");self.fft.setEditable(True);self.fft.setToolTip("Even FFT length 200–32768 (100–16384 spectral lines)")
        self.overlap=self.spin(0,90,0);self.overlap.setSuffix(" %");self.window=QtWidgets.QComboBox();self.window.addItems(["Rectangular","Hann","Blackman","Exponential","Kaiser"]);self.window.setCurrentIndex(1)
        self.avg=self.spin(1,1000,8);self.mode=QtWidgets.QComboBox();self.mode.addItems(["Linear","Exponential","Peak hold"]);self.mode.setCurrentIndex(1);self.reference=self.spin(1,160,1)
        for name,w in [("Run mode",self.analysis),("FFT length",self.fft),("Overlap",self.overlap),("Window",self.window),("Averages",self.avg),("Average mode",self.mode),("Reference / event channel",self.reference)]:f.addRow(name,w)
        l.addWidget(g);self.analysis.currentTextChanged.connect(self.mode_changed)
        row=QtWidgets.QHBoxLayout();l.addLayout(row);self.sine_group=QtWidgets.QGroupBox("Sine tracking");sf=QtWidgets.QFormLayout(self.sine_group);self.sine_lo=self.spin(1,20000,500,1);self.sine_hi=self.spin(2,25000,2000,1);self.sine_band=self.spin(.1,10000,40,1);self.sine_band_mode=QtWidgets.QComboBox();self.sine_band_mode.addItems(["Fixed Hz","Percent of frequency"])
        for k,v in [("Min frequency (Hz)",self.sine_lo),("Max frequency (Hz)",self.sine_hi),("Bandwidth",self.sine_band),("Bandwidth mode",self.sine_band_mode)]:sf.addRow(k,v)
        row.addWidget(self.sine_group,1)
        self.shock_group=QtWidgets.QGroupBox("Transient capture / SRS");sh=QtWidgets.QFormLayout(self.shock_group);self.damping=self.spin(1,99,5,1);self.shock_lo=self.spin(1,19999,100,1);self.shock_hi=self.spin(2,20000,10000,1);self.div=QtWidgets.QComboBox();self.div.addItems(["1","3","6","12","24"]);self.div.setCurrentText("6");self.duration=self.spin(.05,60,.2,2);self.shock_lp=self.spin(0,100000,0,1);self.shock_hp=self.spin(0,100000,0,1);self.shock_dc=QtWidgets.QCheckBox();self.shock_trend=QtWidgets.QCheckBox();self.shock_all=QtWidgets.QCheckBox("Calculate SRS for every source channel")
        for k,v in [("Damping (%)",self.damping),("Min frequency (Hz)",self.shock_lo),("Max frequency (Hz)",self.shock_hi),("Bands per octave",self.div),("Post-trigger seconds",self.duration),("Low-pass Hz (0 off)",self.shock_lp),("Band-pass lower Hz (0 off)",self.shock_hp),("Remove DC",self.shock_dc),("Remove linear trend",self.shock_trend),("SRS all channels",self.shock_all)]:sh.addRow(k,v)
        row.addWidget(self.shock_group,1);self.make_event_setup(l);l.addStretch()
        self.jki_order=QtWidgets.QComboBox()
        self.jki_order.addItems(["Interleaved scans","Channel rows"])
        form.addRow("JKI sample order",self.jki_order)
        self.jki_channels=QtWidgets.QComboBox()
        self.jki_channels.addItems(["Auto","8","16","32"])
        self.jki_auto=QtWidgets.QCheckBox("Estimate rate from arrival times")
        self.jki_auto.setChecked(True)
        form.addRow("JKI clock",self.jki_auto)
        form.addRow("JKI SGL channels",self.jki_channels)
        self.jki_rate=self.spin(1,10000000,102400,2)
        form.addRow("Initial / manual rate (S/s/ch)",self.jki_rate)
        self.daq_channels=QtWidgets.QLineEdit("Dev1/ai0:15")
        self.daq_channels.setToolTip("NI MAX physical voltage inputs in channel order, e.g. Dev1/ai0:15")
        self.daq_rate=self.spin(1,10000000,102400,2)
        self.daq_block=self.spin(1,65536,10240)
        self.daq_limit=self.spin(.001,1000,10,3)
        self.daq_scan=QtWidgets.QPushButton("List NI devices")
        self.daq_scan.clicked.connect(self.list_daq_devices)
        self.daq_widgets=[self.daq_channels,self.daq_rate,self.daq_block,self.daq_limit,self.daq_scan]
        for name,w in zip(("Voltage inputs","Rate (S/s/channel)","Samples/channel/block","Input range (±V)","NI MAX"),self.daq_widgets):
            form.addRow(name,w)
        self.transport_changed()
        self.setup_controls=[self.jki_order,self.jki_auto,self.jki_channels,self.jki_rate,*self.daq_widgets,self.host,self.port,self.reliable,self.transport,self.ns_port,self.ns_data,self.ns_ack,self.jki_local,self.jki_remote,self.analysis,self.fft,self.overlap,self.window,self.avg,self.mode,self.reference,self.sine_lo,self.sine_hi,self.sine_band,self.sine_band_mode,self.damping,self.shock_lo,self.shock_hi,self.div,self.duration,self.shock_lp,self.shock_hp,self.shock_dc,self.shock_trend,self.shock_all]
        for g in self.findChildren(QtWidgets.QFormLayout):
            g.setLabelAlignment(QtCore.Qt.AlignmentFlag.AlignLeft|QtCore.Qt.AlignmentFlag.AlignVCenter);g.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint);g.setVerticalSpacing(8);g.setHorizontalSpacing(18)
        for w in self.setup_controls:
            if isinstance(w,(QtWidgets.QLineEdit,QtWidgets.QComboBox,QtWidgets.QSpinBox,QtWidgets.QDoubleSpinBox)):w.setMinimumWidth(190);w.setMaximumWidth(280)
        for w in (self.host,self.ns_data,self.ns_ack,self.jki_local,self.jki_remote):w.setMaximumWidth(340)
        self.mode_changed(self.analysis.currentText())
    def list_daq_devices(self):
        from daq_input import devices
        try:
            rows=devices()
            text="\n".join(f"{n} — {model}, {c} inputs"+(" (simulated)" if sim else "") for n,model,sim,c in rows)
            QtWidgets.QMessageBox.information(self,"NI-DAQmx devices",text or "No analog input devices found in NI MAX.")
        except RuntimeError as exc:
            QtWidgets.QMessageBox.warning(self,"NI-DAQmx",str(exc))
    def transport_changed(self,*args):
        ns=self.transport.currentText()=="Network Streams";jki=self.transport.currentText() in ("JKI Waveforms","JKI SGL");running=bool(self.worker and self.worker.isRunning())
        form=self.host.parentWidget().layout()
        for w in (self.ns_port,self.ns_data,self.ns_ack):form.setRowVisible(w,ns);w.setEnabled(ns and not running)
        for w in (self.jki_local,self.jki_remote):form.setRowVisible(w,jki);w.setEnabled(jki and not running)
        form.setRowVisible(self.jki_order,self.transport.currentText()=="JKI SGL")
        form.setRowVisible(self.jki_auto,self.transport.currentText()=="JKI SGL")
        form.setRowVisible(self.jki_channels,self.transport.currentText()=="JKI SGL")
        form.setRowVisible(self.jki_rate,self.transport.currentText()=="JKI SGL")
        daq=self.transport.currentText()=="NI-DAQmx"
        if daq and hasattr(self,"config") and not getattr(self,"daq_initialized",False):
            self.daq_initialized=True
            if self.channel_rows()==defaults():
                rows=defaults()
                for row in rows:row[3]="V"
                self.config.put(rows)
        form.setRowVisible(self.host,not daq)
        for w in self.daq_widgets:form.setRowVisible(w,daq)
        for w in (self.port,self.reliable):form.setRowVisible(w,not ns and not jki and not daq)
        self.port.setEnabled(not ns and not jki and not running);self.reliable.setEnabled(not ns and not jki and not running)
    def make_event_setup(self,l):
        g=QtWidgets.QGroupBox("Pre-test verification and recording");f=QtWidgets.QFormLayout(g)
        self.event_folder=QtWidgets.QLineEdit(str(pathlib.Path.home()/"VibrationCaptures"));browse=QtWidgets.QPushButton("Browse…");row=QtWidgets.QHBoxLayout();row.addWidget(self.event_folder,1);row.addWidget(browse);f.addRow("Recording folder",row)
        browse.clicked.connect(self.browse_event);self.event_storage=QtWidgets.QComboBox();self.event_storage.addItems(["TDMS engineering","Raw voltage"]);f.addRow("Recording format",self.event_storage);self.event_seconds=self.spin(.05,86400,600,2);self.event_mode=QtWidgets.QComboBox();self.event_mode.addItems(["Manual","Positive","Negative","Transient"]);self.event_channel=self.spin(1,160,1);self.event_threshold=self.spin(-1000000,1000000,5,3)
        for k,v in [("Recording duration (s)",self.event_seconds),("Trigger mode",self.event_mode),("Trigger channel",self.event_channel),("Threshold (engineering units)",self.event_threshold)]:f.addRow(k,v)
        self.stats_on=QtWidgets.QCheckBox("Statistics log: RMS, min, max, peak with time");self.stats_on.setChecked(True)
        self.stats_on.setToolTip("Writes <name>_stats.csv next to the recording")
        self.stats_interval=self.spin(.1,3600,1,2);self.stats_interval.setSuffix(" s");self.stats_interval.setToolTip("Length of each statistics interval")
        self.stats_on.toggled.connect(self.stats_interval.setEnabled);f.addRow(self.stats_on);f.addRow("Statistics interval",self.stats_interval)
        hint=QtWidgets.QLabel("Arm, then press F6 or Trigger. Threshold modes wait for a crossing.");hint.setWordWrap(True);f.addRow(hint)
        row=QtWidgets.QHBoxLayout();self.verify_btn=QtWidgets.QPushButton("Verify all channels");self.arm_btn=QtWidgets.QPushButton("Arm recording");self.fire_btn=QtWidgets.QPushButton("Trigger (F6)");self.cancel_btn=QtWidgets.QPushButton("Stop recording")
        for b in (self.verify_btn,self.arm_btn,self.fire_btn,self.cancel_btn):row.addWidget(b)
        f.addRow(row);self.event_status=QtWidgets.QLabel("PREVIEW");self.event_size=QtWidgets.QLabel("—");f.addRow("Estimated waveform data",self.event_size);self.event_status.setWordWrap(True);f.addRow("Status",self.event_status);l.addWidget(g)
        self.event_fields=[self.event_folder,browse,self.event_storage,self.event_seconds,self.event_mode,self.event_channel,self.event_threshold,self.stats_on,self.stats_interval]
        self.verify_btn.clicked.connect(self.verify_all);self.arm_btn.clicked.connect(lambda *_:self.arm_event());self.fire_btn.clicked.connect(self.fire_event);self.cancel_btn.clicked.connect(self.cancel_event)
    def browse_event(self):
        p=QtWidgets.QFileDialog.getExistingDirectory(self,"Event folder",self.event_folder.text())
        if p:self.event_folder.setText(p)
    def verify_all(self):
        self.nav.setCurrentIndex(0);self.set_all(True);self.grid_domain.setCurrentText("Time waveform");self.grid_size.setCurrentText("16");self.layout_mode.setCurrentText("Grid");self.freeze.setChecked(False)
        self.note.setText("Preview all source channels — recording status unchanged.")
    def arm_event(self,seconds=None,name=""):
        if not self.worker or not self.worker.isRunning() or self.state.text()!="CONNECTED" or self.frame is None:return
        try:
            rows=self.channel_rows();ch=self.event_channel.value()-1
            if ch>=self.frame[0].data.shape[0] or rows[ch][6]!="1":raise ValueError("Trigger channel must be available and enabled")
            if not self.event_folder.text().strip():raise ValueError("Select an event folder")
            self.worker.capture_command("arm",dict(rows=rows,folder=self.event_folder.text(),seconds=seconds if seconds is not None else self.event_seconds.value(),mode=self.event_mode.currentText(),channel=ch,threshold=self.event_threshold.value(),storage=self.event_storage.currentText(),name=name,stats_interval=self.stats_interval.value() if self.stats_on.isChecked() else 0))
            self.arm_btn.setEnabled(False)
        except (ValueError,queue.Full) as exc:self.note.setText(str(exc))
    def start_datalog(self):
        """One-click recording: arm a manual capture and fire it as soon as the writer reports ARMED."""
        if not self.worker or self.state.text()!="CONNECTED" or self.frame is None:return
        folder=pathlib.Path(self.event_folder.text().strip() or str(pathlib.Path.home()/"VibrationCaptures")).expanduser()
        from acquisition_part1 import safe_name
        try:name=safe_name(self.log_name.text())
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self,"Datalog file name",str(exc));self.log_name.setFocus();return
        try:
            folder.mkdir(parents=True,exist_ok=True);import shutil
            c=self.frame[0].data.shape[0];fs=self.frame[0].fs;enabled=max(1,sum(self.config.item(i,6).checkState()==QtCore.Qt.CheckState.Checked for i in range(c)))
            per_second=enabled*fs*4*(1.15 if self.event_storage.currentText()=="TDMS engineering" else 1.);free=shutil.disk_usage(folder).free-2*1024**3
            seconds=min(86400.,free/per_second)
            if seconds<5:raise OSError(f"Not enough free disk space in {folder} ({max(free,0)/1e9:.1f} GB usable). Choose another folder in Acquisition setup.")
        except OSError as exc:
            QtWidgets.QMessageBox.warning(self,"Datalog cannot start",str(exc));return
        self.event_mode.setCurrentText("Manual");self.event_seconds.setValue(seconds);self.datalog_pending=True;self.event_error_shown=False;self.arm_event(seconds,name)
        if self.arm_btn.isEnabled():self.datalog_pending=False
    def stop_datalog(self):
        self.datalog_pending=False;self.cancel_event()
    def fire_event(self):
        if self.worker and self.worker.capture_status[0]=="ARMED" and self.event_mode.currentText()=="Manual":
            try:self.worker.capture_command("fire")
            except queue.Full:self.note.setText("Event command queue full")
    def cancel_event(self):
        if self.worker:
            try:self.worker.capture_command("cancel")
            except queue.Full:self.note.setText("Event command queue full")
    def update_event(self):
        state,n,target,path=self.worker.capture_status if self.worker else ("PREVIEW",0,0,"")
        active=state in ("ARMING","ARMED","CAPTURING");connected=bool(self.worker and self.worker.isRunning() and self.state.text()=="CONNECTED")
        self.event_status.setText(f"{state} | {n:,}/{target:,} samples/ch | {path}")
        if self.frame is not None:
            c=self.frame[0].data.shape[0];fs=self.frame[0].fs;enabled=sum(self.config.item(i,6).checkState()==QtCore.Qt.CheckState.Checked for i in range(c));self.event_size.setText(f"{enabled} channels · {enabled*fs*4*self.event_seconds.value()/1e9:.3f} GB")
        if state=="FAULT" and getattr(self,"event_error_shown",True) is False:
            self.event_error_shown=True;self.datalog_pending=False;QtWidgets.QMessageBox.warning(self,"Datalog failed",path or "Recording could not start")
        if self.datalog_pending and state=="ARMED":
            self.datalog_pending=False;self.fire_event()
        if self.datalog_pending and state not in ("ARMING","ARMED","PREVIEW") :self.datalog_pending=False
        self.log_start.setVisible(connected and not active);self.log_channels.setVisible(connected and not active);self.log_name.setVisible(connected and not active);self.log_stop.setVisible(connected and active);self.log_state.setVisible(connected and (active or state=="FAULT"))
        self.log_state.setText(f"● LOGGING  {n/max(self.frame[0].fs,1) if self.frame is not None else 0:,.1f} s" if state=="CAPTURING" else ("● Starting…" if active else ("● "+(path or "Datalog failed")[:60] if state=="FAULT" else "")))
        self.verify_btn.setEnabled(connected);self.arm_btn.setEnabled(connected and not active);self.fire_btn.setEnabled(connected and state=="ARMED" and self.event_mode.currentText()=="Manual");self.cancel_btn.setEnabled(connected and active)
        for field in self.event_fields:field.setEnabled(not active)
        self.stats_interval.setEnabled(not active and self.stats_on.isChecked())
        if hasattr(self,"menus"):
            for key,b in (("verify",self.verify_btn),("arm_event",self.arm_btn),("fire_event",self.fire_btn),("cancel_event",self.cancel_btn)):self.menus.actions[key].setEnabled(b.isEnabled())
    def mode_changed(self,mode):
        self.sine_group.setVisible(mode=="Swept sine");self.shock_group.setVisible(mode=="Transient / SRS")
        running=bool(self.worker and self.worker.isRunning())
        self.reference.setEnabled(mode!="Live / FFT" and not running)
        if running and self.worker.settings.get("analysis")!=mode:
            self.worker.settings["analysis"]=mode
        # Peak hold supports amplitude/PSD, not averaged cross estimates.
    def make_channels(self):
        l=self.page();lab=QtWidgets.QLabel("Value = volts × calibration factor / sensitivity + offset. Enable = recorded.");lab.setWordWrap(True);l.addWidget(lab)
        bar=QtWidgets.QHBoxLayout();self.save_channels=QtWidgets.QPushButton("Save setup");self.load_channels=QtWidgets.QPushButton("Recall / import");self.print_channels=QtWidgets.QPushButton("Print setup");self.enable_all=QtWidgets.QPushButton("Enable all");self.enable_none=QtWidgets.QPushButton("Disable all")
        self.unit_btn=QtWidgets.QPushButton("Set unit / sensitivity…");self.unit_btn.setToolTip("Set unit and sensitivity for many channels")
        self.unit_btn.clicked.connect(self.set_unit_sensitivity)
        for b in (self.load_channels,self.save_channels,self.print_channels,self.unit_btn,self.enable_all,self.enable_none):bar.addWidget(b)
        bar.addStretch();l.addLayout(bar)
        self.config=ChannelTable(160,8);self.config.setHorizontalHeaderLabels(["Channel","Name","Direction","Unit","Calibration factor","Offset","Enable","Sensitivity (V/unit)"]);self.config.verticalHeader().hide();self.config.setAlternatingRowColors(True);self.config.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection);self.config.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch);self.config.put(defaults());self.config.error.connect(lambda msg:self.note.setText(msg));l.addWidget(self.config,1)
        self.save_channels.clicked.connect(self.channel_export);self.load_channels.clicked.connect(self.channel_import);self.print_channels.clicked.connect(self.channel_print);self.enable_all.clicked.connect(lambda:self.enable_channels(True));self.enable_none.clicked.connect(lambda:self.enable_channels(False))
    def set_unit_sensitivity(self):
        """Set unit and sensitivity (mV per unit) on several channels. Engineering = volts x factor / sensitivity + offset."""
        if self.worker and self.worker.isRunning():
            self.note.setText("Disconnect first.");return
        dialog=QtWidgets.QDialog(self);dialog.setWindowTitle("Set unit / sensitivity");form=QtWidgets.QFormLayout(dialog)
        unit=QtWidgets.QComboBox();unit.addItems(("g","m/s²","V"))
        sens=QtWidgets.QDoubleSpinBox();sens.setRange(.001,1e6);sens.setDecimals(3);sens.setValue(100.);sens.setSuffix(" mV per unit")
        scope=QtWidgets.QComboBox();scope.addItems(("All 160 channels","Channels ticked in the Live list","Channels enabled for recording"))
        unit.currentTextChanged.connect(lambda text:(sens.setEnabled(text!="V"),sens.setValue(1000.) if text=="V" else None))
        form.addRow("Unit",unit);form.addRow("Sensitivity",sens);form.addRow("Apply to",scope)
        info=QtWidgets.QLabel("A 100 mV/g sensor: unit g, 100 mV per unit. Connect again to apply.");info.setWordWrap(True);form.addRow(info)
        box=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok|QtWidgets.QDialogButtonBox.StandardButton.Cancel);form.addRow(box)
        box.accepted.connect(dialog.accept);box.rejected.connect(dialog.reject)
        if dialog.exec()!=QtWidgets.QDialog.DialogCode.Accepted:return
        if scope.currentIndex()==1:targets=list(self.selected())
        elif scope.currentIndex()==2:targets=[i for i in range(160) if self.config.item(i,6).checkState()==QtCore.Qt.CheckState.Checked]
        else:targets=list(range(160))
        if not targets:self.note.setText("No channels ticked.");return
        for i in targets:self.config.item(i,3).setText(unit.currentText());self.config.item(i,7).setText(f"{sens.value()/1000:g}")
        self.note.setText(f"{len(targets)} channels set to {unit.currentText()} at {sens.value():g} mV per unit. Connect again to apply.")
    def enable_channels(self,enabled):
        for i in range(160):self.config.item(i,6).setCheckState(QtCore.Qt.CheckState.Checked if enabled else QtCore.Qt.CheckState.Unchecked)
    def channel_rows(self):return self.config.rows()
    def channel_export(self):
        path,_=QtWidgets.QFileDialog.getSaveFileName(self,"Save setup","channels.csv","CSV (*.csv);;Excel (*.xlsx);;ASCII tab-separated (*.txt *.tsv)")
        if path:
            try:save(path,self.channel_rows());self.note.setText("Setup saved.")
            except Exception as e:self.note.setText(str(e))
    def channel_import(self):
        path,_=QtWidgets.QFileDialog.getOpenFileName(self,"Recall setup","","Channel setup (*.csv *.xlsx *.txt *.tsv)")
        if path:
            try:self.config.put(load(path));self.note.setText("Setup loaded.")
            except Exception as e:self.note.setText(str(e))
    def channel_print(self):
        try:print_setup(self.channel_rows(),self)
        except (OSError,ValueError) as e:self.note.setText(str(e))
    def make_diagnostics(self):
        l=self.page();g=QtWidgets.QGroupBox("Stream health");f=QtWidgets.QFormLayout(g);self.diag={}
        for k in ("Run","Sequence","First sample","Next sample","DSP blocks","Skipped by live analysis","Invalid blocks","Display frames replaced","Observed payload rate","Current analysis"):
            lab=QtWidgets.QLabel("—");f.addRow(k,lab);self.diag[k]=lab
            if k.startswith("Skipped"):lab.setToolTip("Blocks the live analysis skipped. Recording is not affected.");f.labelForField(lab).setToolTip(lab.toolTip())
        self.jki_details=QtWidgets.QLabel()
        self.jki_details.setWordWrap(True)
        self.jki_details.hide()
        f.addRow(self.jki_details)
        self.transport_health=QtWidgets.QLabel("—");self.transport_health.setWordWrap(True);f.addRow("Receive / writer / analysis",self.transport_health)
        l.addWidget(g);g=QtWidgets.QGroupBox("Simulator trigger history (latest 1,000 events)");gl=QtWidgets.QVBoxLayout(g);self.event_table=self.table_widget(["Run","Sample index","Time (s)"]);gl.addWidget(self.event_table);l.addWidget(g,1)
    def buttons(self,running):
        self.connect_btn.setVisible(not running);self.disconnect_btn.setVisible(running);self.connect_btn.setEnabled(not running);self.disconnect_btn.setEnabled(running)
        for w in self.setup_controls:w.setEnabled(not running)
        self.config.setEnabled(not running);self.load_channels.setEnabled(not running);self.enable_all.setEnabled(not running);self.enable_none.setEnabled(not running)
        self.export_btn.setEnabled(self.displayed is not None);self.export_action.setEnabled(self.export_btn.isEnabled())
        if hasattr(self,"menus"):self.menus.sync(running)
        if not running:self.mode_changed(self.analysis.currentText());self.transport_changed()
        self.update_event()
    def connect_source(self):
        if self.worker and self.worker.isRunning():return
        try:
            rows=self.channel_rows();settings={"transport":self.transport.currentText(),"ns_port":self.ns_port.value(),"ns_data":self.ns_data.text().strip(),"ns_ack":self.ns_ack.text().strip(),"jki_local":self.jki_local.text().strip() or "PC","jki_remote":self.jki_remote.text().strip() or "RT","reliable":self.reliable.isChecked() or self.transport.currentText()=="Network Streams","shock_all":self.shock_all.isChecked(),"analysis":self.analysis.currentText(),"reference":self.reference.value()-1,"sine":(self.sine_lo.value(),self.sine_hi.value(),self.sine_band.value(),self.sine_band_mode.currentIndex()),"shock":(self.damping.value()/100,self.shock_lo.value(),self.shock_hi.value(),int(self.div.currentText()),self.duration.value(),self.shock_lp.value(),self.shock_hp.value(),self.shock_dc.isChecked(),self.shock_trend.isChecked())}
            if settings["transport"] in ("JKI Waveforms","JKI SGL"):
                settings["reliable"]=False
                settings["jki_channels"]=int(self.jki_channels.currentText()) if self.jki_channels.currentIndex() else 0
                settings["jki_interleaved"]=self.jki_order.currentIndex()==0
                settings["jki_auto"]=self.jki_auto.isChecked()
                settings["jki_rate"]=self.jki_rate.value()
            if settings["transport"]=="NI-DAQmx":
                settings["reliable"]=False
                settings["daq"]=(self.daq_channels.text().strip(),self.daq_rate.value(),self.daq_block.value(),self.daq_limit.value())
            fft=int(self.fft.currentText())
            if not 200<=fft<=32768 or fft%2:raise ValueError("FFT length must be even, 200–32768")
            from analysis_modes import validate_sine,validate_srs
            if settings["analysis"]=="Swept sine":validate_sine(*settings["sine"])
            if settings["analysis"]=="Transient / SRS":
                damping,lo,hi,div,duration,lp,hp,dc,trend=settings["shock"];validate_srs(damping,lo,hi,div,lp=lp,hp=hp)
            cal=[(float(r[4])/float(r[7]),float(r[5])) for r in rows]
        except ValueError as exc:self.note.setText(str(exc));return
        self.save_settings()
        if self.worker:self.worker.deleteLater()
        self.grid_order=[];self.names=[r[1] for r in rows];self.units=[r[3] for r in rows];self.frame=None;self.displayed=None;self.fault=False;self.sine_history=[];self.last_sine=None;self.srs_last=None;self.event_table.setRowCount(0);self.freeze.setChecked(False)
        for p,q in self.extra_curves.values():self.wave.removeItem(p);self.spec.removeItem(q)
        self.extra_curves.clear()
        for p,pool in self.pools.items():
            for line in pool.values():p.removeItem(line)
        self.pools.clear();self.legends.clear();self.srs_extra=None
        for p in self.plots:
            if p.plotItem.legend is not None and p is not self.srs:p.plotItem.legend.clear();p.plotItem.legend.setVisible(False)
        self.graphs.clear_data();self.hover_close()
        for p,line in self.grid_plots:line.setData([],[])
        for item in self.empty_items.values():item.show()
        self.cursor_manual=False;self.psd_manual=False
        for line in (self.wave_line,self.spec_line,self.psd_line,self.frf_line,self.coherence_line,self.sine_line,self.sine_phase_line,self.event_wave_line,self.srs_line,self.srs_residual):line.setData([],[])
        self.trigger_marker.hide();self.set_state("CONNECTING");self.note.setText(f"Opening {self.transport.currentText()} stream...");self.buttons(True)
        self.worker=Receiver(self.host.text().strip(),self.port.value(),fft,self.overlap.value(),self.window.currentIndex(),self.avg.value(),self.mode.currentIndex(),self.dll,self,settings,cal)
        self.worker.online.connect(self.online);self.worker.failure.connect(self.error);self.worker.finished.connect(self.ended);self.worker.start()
    def online(self,c,fs,b):
        self.displayed=self.frame=self.srs_last=self.srs_extra=self.last_sine=None
        self.sine_history=[]
        self.grid_order=[]
        self.page_number=0
        self.active_rate=fs
        self.channels=c;names=[f"CH{i+1:03d}" if self.names[i]==f"CH{i+1:03d}" else f"CH{i+1:03d} • {self.names[i]}" for i in range(c)]
        self.selection_busy=True
        for selector in (self.channel,self.random_channel,self.sine_channel):selector.clear();selector.addItems(names)
        self.table.setRowCount(c)
        for i in range(c):
            for j in range(5):
                item=QtWidgets.QTableWidgetItem(names[i] if j==0 else "—")
                if j==0:
                    item.setFlags(item.flags()|QtCore.Qt.ItemFlag.ItemIsUserCheckable);item.setCheckState(QtCore.Qt.CheckState.Checked if (i in self.saved_selection if self.saved_selection is not None else i<4) else QtCore.Qt.CheckState.Unchecked);item.setForeground(self.color(i));item.setToolTip(names[i])
                self.table.setItem(i,j,item)
        # Keep complete IDs and names accessible at smaller widths through horizontal scrolling.
        self.table.setColumnWidth(0,142) # Full channel ID; long custom names available in tooltip / resizable column.
        self.selection_busy=False;self.selection_changed()
        self.filter_channels(self.search.text())
        self.metrics["Channels"].setText(str(c));self.metrics["Sample rate"].setText(f"{fs/1000:g} kHz");self.status_details.setText(f"{c} ch · {fs/1000:g} kHz");self.metrics["Input rate"].setText(f"{c*fs*4/1e6:.2f} MB/s");self.set_state("CONNECTED");self.note.setText(f"{self.transport.currentText()} • {b} samples/channel per block • {self.analysis.currentText()}")
    def error(self,msg):self.fault=True;self.set_state("FAULT / STALE");self.note.setText(msg)
    def ended(self):
        self.hover_close();self.buttons(False)
        if not self.fault:self.set_state("DISCONNECTED / STALE");self.note.setText("Disconnected; displayed data is stale.")
    def disconnect_source(self):
        if self.worker:self.worker.stop()
    CHANNEL_FILTERS=("All channels","Selected on graphs","Not selected","Recording on","Recording off","Direction X","Direction Y","Direction Z","Acceleration units")
    def channel_shown(self,i,mode,text=""):
        item=self.table.item(i,0)
        if text.casefold() not in item.text().casefold():return False
        if mode==0:return True
        checked=item.checkState()==QtCore.Qt.CheckState.Checked
        if mode==1:return checked
        if mode==2:return not checked
        if mode in (3,4):
            enabled=self.config.item(i,6) is not None and self.config.item(i,6).checkState()==QtCore.Qt.CheckState.Checked
            return enabled if mode==3 else not enabled
        if mode in (5,6,7):
            cell=self.config.item(i,2);return cell is not None and cell.text().strip().upper().endswith("XYZ"[mode-5])
        if mode==8:
            from acceleration_units import si_factor
            return i<len(self.units) and si_factor(self.units[i],self.raw_accel.currentText()) is not None
        return True
    def filter_channels(self,text=None):
        """Show the channels that match the search text and the Show filter. Selection is never changed."""
        text=self.search.text() if text is None else text;mode=self.channel_filter.currentIndex() if hasattr(self,"channel_filter") else 0
        for i in range(self.table.rowCount()):self.table.setRowHidden(i,not self.channel_shown(i,mode,text))
    def update_cursor(self,*args):
        if self.displayed is None:return
        f,r,*_=self.displayed;ids=self.selected()
        if r["amplitude"] is None or not ids:return
        c=self.channel.currentIndex();c=c if c in ids else ids[0]
        x=10**self.cursor_line.value() if self.spec.plotItem.ctrl.logXCheck.isChecked() else self.cursor_line.value()
        k=int(np.argmin(np.abs(r["frequency"]-x)));v=r["amplitude"][c,k]
        g=self.filter_gain(r["frequency"],False,c)
        if g is not None:v=v*g[k]
        self.cursor_value.setText(f"CH{c+1:03d}  •  {r['frequency'][k]:,.2f} Hz  |  "+self.reading(v,c,"amp"))
    def update_rms_units(self,*args):
        from acceleration_units import rms_text
        mode=self.rms_output.currentIndex()
        self.table.horizontalHeaderItem(1).setText(("RMS","g RMS","m/s² RMS","dB","dB")[mode])
        msg=""
        if mode and self.raw_accel.currentIndex()==0 and "raw" in getattr(self,"units",[]):
            msg="Choose the raw input unit to convert RMS."
        elif mode>=3:
            msg="Min, Max and Peak stay linear."
        self.rms_hint.setText(msg);self.rms_hint.setVisible(bool(msg))
        if self.displayed is None:return
        stats=self.displayed[1]["stats"]
        if len(stats)!=self.table.rowCount():return
        with QtCore.QSignalBlocker(self.table):
            for i,values in enumerate(stats):
                item=self.table.item(i,1)
                item.setText(rms_text(values["rms"],self.units[i],self.raw_accel.currentText(),mode))
                item.setToolTip("Set acceleration units and sensitivity in Channel setup" if item.text()=="—" else self.rms_output.currentText() if mode else self.units[i])

    def jki_status(self):
        from jki_status import update
        update(self)
    def tick(self):
        self.update_event()
        if not self.worker:return
        pipeline=getattr(self.worker,"pipeline",None)
        if pipeline:
            self.transport_health.setText(f"Received {pipeline.received:,} | writer accepted {pipeline.committed:,} | analysis skipped {pipeline.skipped:,} | reconnects {pipeline.reconnects} | "+(pipeline.failure or pipeline.analysis_failure or ("Previous DSP error: "+pipeline.last_analysis_error if getattr(pipeline,"last_analysis_error","") else "Healthy")))
        value=self.worker.latest.take()
        if value is not None:self.frame=value
        if self.frame is None:return
        if pipeline and pipeline.monitor:
            f=self.frame[0]
            if f.run!=pipeline.segment or f.data.shape[0]!=self.channels or f.fs!=getattr(self,"active_rate",None):return
        # Wait for the queued online signal to initialize the channel widgets.
        if self.state.text()=="CONNECTING":return
        f,r,tr,count,elapsed=self.frame;self.metrics["Blocks"].setText(f"{count:,}");self.metrics["Trigger sample"].setText("—" if tr is None else f"{tr:,}")
        if value is not None:
            s=r["info"].stream
            vals=[f.run,f.seq,f.first,s.next_sample,s.processed_blocks,s.missing_samples,s.invalid_blocks,self.worker.latest.replaced,f"{count*f.data.nbytes/max(elapsed,.001)/1e6:.2f} MB/s",self.analysis.currentText()]
            for lab,v in zip(self.diag.values(),vals):lab.setText(str(v))
            events=r.get("events",())
            if len(events)!=self.event_table.rowCount() or (events and self.event_table.item(len(events)-1,1).text()!=str(events[-1][1])):
                self.event_table.setRowCount(len(events))
                for i,e in enumerate(events):
                    for j,v in enumerate(e):self.event_table.setItem(i,j,QtWidgets.QTableWidgetItem(str(v) if j<2 else f"{v:.6f}"))
            if r.get("sine") is not None:
                info,rows=r["sine"]
                if self.last_sine!=info.next_sample:self.sine_history.append((info.frequency_hz,rows));self.sine_history=self.sine_history[-2000:];self.last_sine=info.next_sample
        # Rendering is expensive: redraw only for a new frame (or an explicit request).
        if self.freeze.isChecked() or (self.displayed is self.frame and not self.redraw):return
        now=time.monotonic()
        if not self.redraw and now-self.last_render<self.render_period:return
        self.last_render=now
        self.message_wave=None
        self.displayed=self.frame
        if pipeline and pipeline.monitor:
            self.message_wave,r=self.jki_waveform(pipeline.monitor,f,r)
            self.displayed=(f,r,*self.frame[2:])
            n=self.message_wave.shape[1]
            self.status_details.setText(f"{len(self.message_wave)} ch · {n*1000/f.fs:.1f} ms")
            self.status_details.setToolTip(f"{n:,} samples per channel at {f.fs:g} S/s")
        self.redraw=False;self.export_btn.setEnabled(r["amplitude"] is not None);self.export_action.setEnabled(self.export_btn.isEnabled())
        if self.table.rowCount()!=f.data.shape[0]:return
        page=self.pages.currentIndex()
        if page==0:self.render_live()
        elif page==1:self.render_random()
        if r.get("sine") is not None:
            info,rows=r["sine"];k=self.sine_channel.currentIndex();x=rows[k];self.sine_values.setText(f"{info.frequency_hz:.2f} Hz | Fundamental RMS {x['fundamental_rms']:.5g} | Broadband RMS {x['broadband_rms']:.5g} | Transmissibility {x['transmissibility']:.4g}")
            if page==2:self.render_sine()
        elif r.get("mode")=="Swept sine":
            # Keep the curve through sweep turnarounds, where tracking is briefly invalid.
            self.sine_values.setText(r.get("mode_error") or "Awaiting valid reference"+(" (showing earlier points)" if self.sine_history else ""))
        if r.get("shock") is not None:
            self.empty_items[self.event_wave].hide();self.empty_items[self.srs].hide()
            i,hz,bins,raw=r["shock"];self.srs_last=(f,i,hz,bins,raw);self.srs_extra=(r["shock_all"],r["shock_waves"],r["shock_ref"],r["shock_ids"])
            if page==3:self.render_srs()
        elif r.get("mode")=="Transient / SRS" and (self.srs_last is None or r.get("shock_note") or r.get("mode_error")):
            self.shock_values.setText(r.get("mode_error") or r.get("shock_note") or "Awaiting trigger — press Capture now to take a snapshot")
        if page==0:
            self.selection_busy=True
            self.update_rms_units()
            for i,s in enumerate(r["stats"]):
                for j,k in enumerate(("minimum","maximum","peak"),2):self.table.item(i,j).setText(f"{s[k]:.5g}");self.table.item(i,j).setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight|QtCore.Qt.AlignmentFlag.AlignVCenter)
            self.selection_busy=False
            self.graphs.refresh_all()
    def export(self):
        if self.displayed is None:return
        f,r,*_=self.displayed
        c=self.channel.currentIndex()
        if r["amplitude"] is None or not 0<=c<f.data.shape[0]:return
        path,_=QtWidgets.QFileDialog.getSaveFileName(self,"Export displayed FFT snapshot",f"CH{c+1:03d}_sample{f.first}.csv","CSV (*.csv)")
        if not path:return
        try:
            with open(path,"w",newline="",encoding="utf-8") as file:
                writer=csv.writer(file);writer.writerow(["run_id","waveform_block_first_sample","fft_window_first_sample","channel","frequency_hz","peak_amplitude","psd","unit"])
                for hz,a,p in zip(r["frequency"],r["amplitude"][c],r["psd"][c]):writer.writerow([f.run,f.first,r["info"].window_first,c+1,hz,a,p,self.units[c]])
        except OSError as e:self.note.setText(str(e))
    def restore_settings(self,load=True):
        """Start-up (launchers only): apply the last saved settings and from now on keep saving them. Returns True if any were found."""
        self.persist_enabled=True
        if not load:return False
        import persist
        found=persist.load(self)
        if found:self.update_page_controls()
        return found
    def save_settings(self):
        if getattr(self,"persist_enabled",False):
            import persist;persist.save(self)
    def closeEvent(self,event):
        QtCore.QSettings("Dynaspede","VibrationDAS").setValue("geometry",self.saveGeometry());self.save_settings()
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            if not self.worker.wait(7000):event.ignore();self.note.setText("Receiver stopping; close again.");return
        from run_review import RunReview
        for dialog in self.findChildren(RunReview):dialog.close()
        event.accept()
def app_icon():
    """Window and taskbar icon: the Dynaspede emblem, or a mark drawn in code if the logo file is missing."""
    import branding;custom=branding.brand_icon()
    if custom is not None:return custom
    icon=QtGui.QIcon()
    for n in (16,24,32,48,64,128,256):
        pix=QtGui.QPixmap(n,n);pix.fill(QtCore.Qt.GlobalColor.transparent);q=QtGui.QPainter(pix);q.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        q.setBrush(QtGui.QColor("#1769d2"));q.setPen(QtCore.Qt.PenStyle.NoPen);q.drawRoundedRect(QtCore.QRectF(0,0,n,n),n*.22,n*.22)
        path=QtGui.QPainterPath();path.moveTo(n*.12,n*.55)
        for k in range(1,9):path.lineTo(n*(.12+.76*k/8),n*(.5+(.28 if k%2 else -.28)*(1 if k<7 else .4)))
        pen=QtGui.QPen(QtGui.QColor("white"),max(1.2,n*.075));pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap);pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin);q.setPen(pen);q.setBrush(QtCore.Qt.BrushStyle.NoBrush);q.drawPath(path);q.end();icon.addPixmap(pix)
    return icon
def main():
    p=argparse.ArgumentParser();p.add_argument("--dll");p.add_argument("--host");p.add_argument("--port",type=int);p.add_argument("--no-splash",action="store_true");p.add_argument("--reset-settings",action="store_true");a=p.parse_args()
    if sys.platform=="win32":
        try:C.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Dynaspede.VibrationDAS.1")
        except Exception:pass
    app=QtWidgets.QApplication(sys.argv[:1]);app.setApplicationName("Vibration DAS");app.setApplicationDisplayName("Vibration DAS");app.setOrganizationName("Dynaspede");app.setStyle("Fusion");app.setWindowIcon(app_icon());pg.setConfigOptions(antialias=False)
    splash=None
    if not a.no_splash and not os.environ.get("VIB_NO_SPLASH"):
        import splash as splash_module
        splash=splash_module.Splash();splash.show();splash.step("Building workspace",0.5)
    win=Dashboard(a.dll);win.setWindowIcon(app.windowIcon());win.restore_settings(load=not a.reset_settings)
    if a.host is not None:win.host.setText(a.host)
    if a.port is not None:win.port.setValue(a.port)
    if splash is not None:splash.step("Opening workstation",0.92);splash.finish(win)
    else:win.show()
    return app.exec()
if __name__=="__main__":sys.exit(main())
