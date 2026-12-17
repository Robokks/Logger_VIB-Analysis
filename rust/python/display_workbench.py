"""General-purpose plot review, picked points and batch reporting."""
import csv,pathlib,html,io,json
import numpy as np
from scipy.signal import find_peaks
from PySide6 import QtCore,QtGui,QtWidgets,QtPrintSupport
import pyqtgraph as pg
from pyqtgraph.exporters import ImageExporter
def peaks(x,y,lo,hi,amin,amax):
    x=np.asarray(x);y=np.asarray(y)
    if x.shape!=y.shape or x.ndim!=1 or not np.isfinite(x).all() or lo>hi or amin>amax:raise ValueError("Invalid peak range")
    clean=np.where(np.isfinite(y),y,-np.inf)
    k=find_peaks(clean)[0]
    k=k[(x[k]>=lo)&(x[k]<=hi)&(y[k]>=amin)&(y[k]<=amax)]
    return sorted([(float(x[i]),float(y[i])) for i in k],key=lambda a:-a[1])
def image_bytes(plot):
    exp=ImageExporter(plot.plotItem);exp.parameters()["width"]=1200
    im=exp.export(toBytes=True);buf=QtCore.QBuffer();buf.open(QtCore.QIODevice.OpenModeFlag.WriteOnly);im.save(buf,"PNG");return bytes(buf.data())
def report(plots,points,pdf=None,parent=None):
    doc=QtGui.QTextDocument();s="<h1>Vibration analysis plots</h1>"
    for title,plot in plots:
        url=QtCore.QUrl(f"plot-{len(s)}.png");doc.addResource(QtGui.QTextDocument.ResourceType.ImageResource,url,QtGui.QImage.fromData(image_bytes(plot),"PNG"))
        s+=f"<h2>{html.escape(title)}</h2><img width='680' src='{url.toString()}'/>"
        s+="<table border='1' cellpadding='4'><tr><th>Series</th><th>X</th><th>Y</th></tr>"
        for name,x,y in points.get(title,[]):s+=f"<tr><td>{html.escape(name)}</td><td>{x:.7g}</td><td>{y:.7g}</td></tr>"
        s+="</table>"
    doc.setHtml(s);printer=QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.PrinterMode.HighResolution)
    if pdf:printer.setOutputFormat(QtPrintSupport.QPrinter.OutputFormat.PdfFormat);printer.setOutputFileName(str(pdf))
    elif QtPrintSupport.QPrintDialog(printer,parent).exec()!=QtWidgets.QDialog.DialogCode.Accepted:return False
    doc.print_(printer);return True
def word_report(plots,series,points,path,waterfalls=None,tracking=None):
    from docx import Document
    from word_chart import add_chart
    doc=Document();doc.add_heading("Vibration analysis plots",0);root=pathlib.Path(path).with_suffix("")
    doc.add_paragraph("Native editable XY charts: in desktop Word use Chart Design > Edit Data to inspect or edit the embedded workbook. Hovering may show individual plotted values, depending on Word version. Word cannot provide the workstation's moving crosshair, snap-to-peak or live delta cursors. Cursor markers and tables are snapshots. Charts use linear raw numeric axes, not workstation display transforms.")
    companion={}
    for i,(title,p) in enumerate(plots):
        doc.add_heading(title,1);rows=list(series[title]);marked=list(points.get(title,[]));cursor=(tracking or {}).get(title);chart_rows=rows
        xlabel=p.getAxis("bottom").labelText or "X";ylabel=p.getAxis("left").labelText or "Y"
        for axis,label in (("bottom",xlabel),("left",ylabel)):
            unit=p.getAxis(axis).labelUnits
            if unit:
                if axis=="bottom":xlabel=label+" ("+unit+")"
                else:ylabel=label+" ("+unit+")"
        if waterfalls and title in waterfalls:
            tt,h,z=waterfalls[title];rows=[(f"Time {time:.9g} s",h,z[j]) for j,time in enumerate(tt)];idx=set(np.linspace(0,len(tt)-1,min(16,len(tt)),dtype=int))
            if cursor is not None:
                freq,time,level=cursor;j=int(np.argmin(abs(tt-time)));idx.add(j);marked.append((f"Tracking cursor at {tt[j]:.9g} s",freq,level))
            chart_rows=[rows[j] for j in sorted(idx)];xlabel="Frequency (Hz)";ylabel="Power (dB)"
            doc.add_paragraph(f"Word cannot reproduce the interactive waterfall heatmap. This editable XY chart shows {len(chart_rows)} representative time slices of {len(rows)}; the CSV includes every exported slice.")
        elif cursor is not None:
            name,x,y=cursor;marked.append(("Tracking: "+name,x,y))
        reduced,companion[title]=add_chart(doc,title,chart_rows,marked,xlabel,ylabel)
        if reduced:
            doc.add_paragraph("Long traces use a min/max envelope in the editable chart and browser companion. Full numeric data are preserved in the CSV. "+ "; ".join(f"{name}: {n:,} source points → {m:,} chart points" for name,n,m in reduced))
        csvpath=root.with_name(root.name+f"_plot_{i+1}.csv")
        with csvpath.open("w",newline="",encoding="utf-8") as f:
            w=csv.writer(f);w.writerow(["series","x","y"])
            for name,x,y in rows:w.writerows((name,a,b) for a,b in zip(x,y))
        doc.add_paragraph("Full numeric plot data: "+csvpath.name)
        tab=doc.add_table(rows=1,cols=3)
        for c,value in zip(tab.rows[0].cells,["Series / cursor","X","Y"]):c.text=value
        for name,x,y in marked:
            for c,value in zip(tab.add_row().cells,[name,f"{x:.16g}",f"{y:.16g}"]):c.text=value
    interactive_companion(root.with_name(root.name+"_cursor.html"),companion)
    doc.add_paragraph("Interactive cursor companion: "+root.name+"_cursor.html (open in browser; same data as the chart).")
    doc.save(path)
def interactive_companion(path,series):
    data={title:[{"name":name,"x":np.asarray(x,dtype=float).tolist(),"y":np.asarray(y,dtype=float).tolist()} for name,x,y in rows] for title,rows in series.items()}
    # Strict JSON; replace invalid samples with null before writing.
    for rows in data.values():
        for r in rows:
            for k in ("x","y"):r[k]=[v if np.isfinite(v) else None for v in r[k]]
    payload=json.dumps(data,allow_nan=False).replace("<","\\u003c")
    page="""<!doctype html><html><meta charset="utf-8"><title>Vibration cursor</title><style>body{font:16px Segoe UI,Arial;margin:24px;background:#f0f3f8;color:#12263e}canvas{background:white;border:1px solid #cad4e0;width:100%;max-width:1100px}select{padding:8px}pre{font:16px Consolas}</style><h2>Vibration analysis — numeric cursor</h2><select id="plot"></select> <select id="series"></select><p>Move the pointer across the graph to inspect a data sample.</p><canvas id="graph" width="1100" height="480"></canvas><pre id="readout"></pre><script id="data" type="application/json">"""+payload+"""</script><script>const d=JSON.parse(document.getElementById("data").textContent),p=document.getElementById("plot"),s=document.getElementById("series"),c=document.getElementById("graph"),ctx=c.getContext("2d"),o=document.getElementById("readout");for(const k of Object.keys(d))p.add(new Option(k,k));function select(){s.replaceChildren();for(let i=0;i<(d[p.value]||[]).length;i++)s.add(new Option(d[p.value][i].name,i));draw()}let bounds;function draw(cursor){ctx.clearRect(0,0,c.width,c.height);const r=d[p.value]?.[s.value];if(!r)return;let xmin=Infinity,xmax=-Infinity,ymin=Infinity,ymax=-Infinity;for(let i=0;i<r.x.length;i++){const x=r.x[i],y=r.y[i];if(x===null||y===null)continue;xmin=Math.min(xmin,x);xmax=Math.max(xmax,x);ymin=Math.min(ymin,y);ymax=Math.max(ymax,y)}if(!isFinite(xmin))return;const X=x=>50+(x-xmin)/Math.max(xmax-xmin,1e-20)*1020,Y=y=>430-(y-ymin)/Math.max(ymax-ymin,1e-20)*400;bounds={xmin,xmax,r};ctx.strokeStyle="#cbd5e1";ctx.strokeRect(50,30,1020,400);ctx.strokeStyle="#1769d2";ctx.beginPath();let started=false;for(let i=0;i<r.x.length;i++){if(r.x[i]===null||r.y[i]===null){started=false;continue}if(started)ctx.lineTo(X(r.x[i]),Y(r.y[i]));else ctx.moveTo(X(r.x[i]),Y(r.y[i]));started=true}ctx.stroke();ctx.fillText(String(xmin),50,450);ctx.fillText(String(xmax),990,450);ctx.fillText(String(ymax),5,30);ctx.fillText(String(ymin),5,430);if(cursor!==undefined){let best=-1,dist=Infinity;for(let i=0;i<r.x.length;i++){if(r.x[i]===null||r.y[i]===null)continue;let delta=Math.abs(r.x[i]-cursor);if(delta<dist){best=i;dist=delta}}if(best>=0){ctx.strokeStyle="#cf5c35";ctx.beginPath();ctx.moveTo(X(r.x[best]),30);ctx.lineTo(X(r.x[best]),430);ctx.stroke();o.textContent=r.name+" | x="+r.x[best]+" | y="+r.y[best]}}}p.onchange=select;s.onchange=()=>draw();c.onpointermove=e=>{if(!bounds)return;const a=c.getBoundingClientRect(),q=((e.clientX-a.left)*c.width/a.width-50)/1020;draw(bounds.xmin+Math.max(0,Math.min(1,q))*(bounds.xmax-bounds.xmin))};select();</script></html>"""
    pathlib.Path(path).write_text(page,encoding="utf-8")
class PlotReview(QtWidgets.QDialog):
    """Snapshot review does not interfere with acquisition or mutate raw files."""
    def __init__(self,owner,include_live=True):
        super().__init__(owner);self.owner=owner;self.setWindowTitle("Plot review and reporting");self.resize(1100,760);self.series={};self.plots={};self.points={};self.markers={};self.tile_windows=[];self.tracking={};self.tracking_points={};self.waterfalls={};self.include_live=include_live
        l=QtWidgets.QVBoxLayout(self);bar=QtWidgets.QHBoxLayout();l.addLayout(bar)
        self.pick=QtWidgets.QComboBox();bar.addWidget(self.pick,1)
        self.lo=QtWidgets.QDoubleSpinBox();self.hi=QtWidgets.QDoubleSpinBox();self.amin=QtWidgets.QDoubleSpinBox();self.amax=QtWidgets.QDoubleSpinBox()
        for s,v,label in [(self.lo,0,"X min"),(self.hi,10000,"X max"),(self.amin,0,"Y min"),(self.amax,1e9,"Y max")]:
            s.setRange(-1e12,1e12);s.setDecimals(3);s.setValue(v);bar.addWidget(QtWidgets.QLabel(label));bar.addWidget(s)
        self.auto=QtWidgets.QPushButton("Pick peaks");self.clear=QtWidgets.QPushButton("Clear");bar.addWidget(self.auto);bar.addWidget(self.clear)
        self.pick_all=QtWidgets.QPushButton("Pick all");bar.addWidget(self.pick_all);self.pick_all.clicked.connect(self.auto_all)
        self.tabs=QtWidgets.QTabWidget();l.addWidget(self.tabs,3);self.table=QtWidgets.QTableWidget(0,4);self.table.setHorizontalHeaderLabels(["Plot","Series","X","Y"]);self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch);l.addWidget(self.table,1)
        row=QtWidgets.QHBoxLayout();l.addLayout(row)
        for label,fn in [("Print selected",lambda:self.output(False,False)),("Print all",lambda:self.output(True,False)),("PDF selected",lambda:self.output(False,True)),("PDF all",lambda:self.output(True,True)),("Word selected + data",lambda:self.word(False)),("Word all + data",lambda:self.word(True)),("Batch channels",self.batch_live),("Tile plots",self.tile)]:
            if label=="Batch channels" and not include_live:continue
            b=QtWidgets.QPushButton(label);b.clicked.connect(fn);row.addWidget(b)
        self.auto.clicked.connect(self.pick_auto);self.clear.clicked.connect(self.clear_points);self.pick.currentTextChanged.connect(self.select)
        self.tabs.currentChanged.connect(self.tab_changed)
        bar2=QtWidgets.QHBoxLayout();self.track=QtWidgets.QCheckBox("Tracking cursor");self.track.setChecked(True);self.track_readout=QtWidgets.QLabel("Move over plot");bar2.addWidget(self.track);bar2.addWidget(self.track_readout,1);l.insertLayout(1,bar2);self.track.toggled.connect(self.toggle_tracking)
        for p,z in (list(owner.graphs.items.items()) if include_live else []):
            data=[(r["name"],r["x"].copy(),r["y"].copy()) for line,r in z["curves"].items() if line.isVisible() and line in p.plotItem.listDataItems() and line.xData is not None and len(line.xData)]
            if data:
                title=self.add_plot(z["key"],data)
                if z.get("lines"):
                    name,x,y=data[0];valid=np.flatnonzero(np.isfinite(x)&np.isfinite(y))
                    for j,line in enumerate(z["lines"]):
                        if line.isVisible() and len(valid):
                            pos=10**line.value() if p.plotItem.ctrl.logXCheck.isChecked() else line.value()
                            k=valid[np.argmin(abs(x[valid]-pos))];self.add_point(title,f"C{j+1}: {name}",float(x[k]),float(y[k]))
    def add_plot(self,title,data):
        if title in self.plots:title+=f" ({len(self.plots)+1})"
        p=pg.PlotWidget(background="#192739" if self.owner.dark else "w");p.setTitle(title);p.showGrid(x=True,y=True);p.addLegend()
        for i,(name,x,y) in enumerate(data):p.plot(x,y,pen=pg.mkPen(pg.intColor(i,max(1,len(data))),width=1.3),name=name)
        p.scene().sigMouseClicked.connect(lambda ev,t=title:self.manual(t,ev))
        self.register_plot(title,p,data);return title
    def register_plot(self,title,p,data):
        self.plots[title]=p;self.series[title]=data;self.points[title]=[];self.markers[title]=[]
        vx=pg.InfiniteLine(angle=90,pen=pg.mkPen("#1769d2"));hy=pg.InfiniteLine(angle=0,pen=pg.mkPen("#1769d2"))
        for line in (vx,hy):p.addItem(line,ignoreBounds=True);line.hide()
        self.tracking[title]=(vx,hy);p.scene().sigMouseMoved.connect(lambda pos,t=title:self.track_scene(t,pos))
        self.tabs.addTab(p,title);self.pick.addItem(title);self.pick.setCurrentText(title);self.tabs.setCurrentWidget(p)
    def tab_changed(self,i):
        if i>=0:self.pick.setCurrentText(self.tabs.tabText(i));self.track_readout.setText("Move over plot")
    def toggle_tracking(self,on):
        if not on:
            for pair in self.tracking.values():
                for line in pair:line.hide()
            self.tracking_points.clear();self.track_readout.setText("Tracking disabled")
    def track_scene(self,title,pos):
        p=self.plots[title]
        if self.track.isChecked() and p is self.tabs.currentWidget() and p.plotItem.vb.sceneBoundingRect().contains(pos):
            v=p.plotItem.vb.mapSceneToView(pos);self.track_at(title,v.x(),v.y())
    def track_at(self,title,x,y):
        if not self.track.isChecked():return None
        if title in self.waterfalls:
            t,h,z=self.waterfalls[title];i=int(np.argmin(abs(h-x)));j=int(np.argmin(abs(t-y)));a,b,v=float(h[i]),float(t[j]),float(z[j,i]);result=(a,b,v);label=f"{a:.7g} Hz | {b:.7g} s | {v:.5g} dB"
        else:
            candidates=[]
            for name,xx,yy in self.series[title]:
                xx=np.asarray(xx);yy=np.asarray(yy);valid=np.flatnonzero(np.isfinite(xx)&np.isfinite(yy))
                if len(valid):
                    k=valid[np.argmin(abs(xx[valid]-x))];candidates.append((abs(float(yy[k])-y),name,float(xx[k]),float(yy[k])))
            if not candidates:return None
            _,name,a,b=min(candidates);result=(name,a,b);label=f"{name} | X {a:.8g} | Y {b:.8g}"
        self.tracking_points[title]=result;vx,hy=self.tracking[title];vx.setValue(a);hy.setValue(b);vx.show();hy.show();self.track_readout.setText(label);return result
    def add_waterfall(self,title,t,h,z):
        if title in self.plots:title+=f" ({len(self.plots)+1})"
        p=pg.PlotWidget(background="#192739" if self.owner.dark else "w");p.setTitle(title);p.setLabel("bottom","Frequency",units="Hz");p.setLabel("left","Time",units="s")
        im=pg.ImageItem(z,axisOrder="row-major");df=h[1]-h[0];dt=t[1]-t[0] if len(t)>1 else 1.
        im.setRect(QtCore.QRectF(h[0]-df/2,t[0]-dt/2,df*len(h),dt*len(t)));im.setLookupTable(pg.colormap.get("viridis").getLookupTable());p.addItem(im);p.autoRange()
        levels=(float(np.min(z)),float(np.max(z)));levels=(levels[0],levels[1] if levels[1]>levels[0] else levels[0]+1)
        color=pg.ColorBarItem(values=levels,colorMap=pg.colormap.get("viridis"),label="dB re 1 unit²/bin",interactive=False);color.setImageItem(im,insert_in=p.plotItem)
        self.waterfalls[title]=(t,h,z);self.register_plot(title,p,[]);return title
    def select(self,title):
        if title in self.plots:self.tabs.setCurrentWidget(self.plots[title])
    def add_point(self,title,name,x,y):
        self.points[title].append((name,x,y));p=self.plots[title]
        item=pg.ScatterPlotItem([x],[y],symbol="o",size=9,brush="#e76f51");p.addItem(item);self.markers[title].append(item)
        r=self.table.rowCount();self.table.insertRow(r)
        for j,v in enumerate((title,name,f"{x:.8g}",f"{y:.8g}")):self.table.setItem(r,j,QtWidgets.QTableWidgetItem(v))
    def auto_all(self):
        for title in self.series:self.pick_auto(title)
    def pick_auto(self,title=None):
        if not isinstance(title,str):title=self.pick.currentText()
        if title not in self.series:return
        try:
            for name,x,y in self.series[title]:
                for a,b in peaks(x,y,self.lo.value(),self.hi.value(),self.amin.value(),self.amax.value())[:50]:self.add_point(title,name,a,b)
        except ValueError as e:QtWidgets.QMessageBox.warning(self,"Peak range",str(e))
    def manual(self,title,event):
        if event.button()!=QtCore.Qt.MouseButton.LeftButton:return
        p=self.plots[title]
        if not p.sceneBoundingRect().contains(event.scenePos()):return
        pos=p.plotItem.vb.mapSceneToView(event.scenePos());x=pos.x();y=pos.y()
        candidates=[]
        for name,a,b in self.series[title]:
            valid=np.flatnonzero((a>=self.lo.value())&(a<=self.hi.value())&(b>=self.amin.value())&(b<=self.amax.value())&np.isfinite(b))
            if len(valid):
                k=valid[np.argmin(np.abs(a[valid]-x))];candidates.append((abs(float(b[k])-y),name,float(a[k]),float(b[k])))
        if candidates:
            _,name,a,b=min(candidates);self.add_point(title,name,a,b)
    def clear_points(self):
        self.table.setRowCount(0)
        for title,p in self.plots.items():
            for item in self.markers[title]:p.removeItem(item)
            self.markers[title]=[];self.points[title]=[]
    def chosen(self,all_):
        return list(self.plots.items()) if all_ else [(self.pick.currentText(),self.plots[self.pick.currentText()])] if self.pick.currentText() in self.plots else []
    def output(self,all_,pdf):
        chosen=self.chosen(all_)
        if not chosen:return
        path=None
        if pdf:
            path,_=QtWidgets.QFileDialog.getSaveFileName(self,"Plot report","plots.pdf","PDF (*.pdf)")
            if not path:return
        report(chosen,self.points,path,self)
    def batch_live(self):
        if self.owner.displayed is None:return
        f,r,*_=self.owner.displayed;ids=self.owner.selected();a=r["amplitude"]
        if a is None:return
        for i in ids:
            name=f"CH{i+1:03d}";self.add_plot(name+" FFT",[(name,r["frequency"].copy(),a[i].copy())]);self.add_plot(name+" time",[(name,np.arange(f.data.shape[1])*1000/f.fs,f.data[i].copy())])
    def tile(self):
        dialog=QtWidgets.QDialog(self);dialog.setWindowTitle("Tiled review");dialog.resize(1100,800);outer=QtWidgets.QVBoxLayout(dialog);scroll=QtWidgets.QScrollArea();scroll.setWidgetResizable(True);outer.addWidget(scroll);body=QtWidgets.QWidget();grid=QtWidgets.QGridLayout(body);scroll.setWidget(body)
        for i,(title,rows) in enumerate(self.series.items()):
            p=pg.PlotWidget(background="#192739" if self.owner.dark else "w");p.setMinimumHeight(240);p.setTitle(title);p.addLegend();p.showGrid(x=True,y=True)
            if title in self.waterfalls:
                t,h,z=self.waterfalls[title];df=h[1]-h[0];dt=t[1]-t[0] if len(t)>1 else 1.;im=pg.ImageItem(z,axisOrder="row-major");im.setRect(QtCore.QRectF(h[0]-df/2,t[0]-dt/2,df*len(h),dt*len(t)));im.setLookupTable(pg.colormap.get("viridis").getLookupTable());p.addItem(im);p.setLabel("bottom","Frequency",units="Hz");p.setLabel("left","Time",units="s")
            for j,(name,x,y) in enumerate(rows):p.plot(x,y,name=name,pen=pg.intColor(j,max(1,len(rows))))
            grid.addWidget(p,i//2,i%2)
        self.tile_windows.append(dialog);dialog.finished.connect(lambda:self.tile_windows.remove(dialog) if dialog in self.tile_windows else None);dialog.show()
    def word(self,all_=True):
        if not self.plots:return
        path,_=QtWidgets.QFileDialog.getSaveFileName(self,"Word plot report","plots.docx","Word (*.docx)")
        if path:
            try:
                chosen=self.chosen(all_);word_report(chosen,{k:self.series[k] for k,_ in chosen},self.points,path,self.waterfalls,self.tracking_points)
            except Exception as exc:QtWidgets.QMessageBox.warning(self,"Word report",str(exc))
class Waterfall(QtWidgets.QDialog):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.setWindowTitle("Live FFT waterfall");self.resize(900,580);self.rows=[];self.key=None;self.last=None
        l=QtWidgets.QVBoxLayout(self);bar=QtWidgets.QHBoxLayout();self.enabled=QtWidgets.QCheckBox("Enabled");self.enabled.setChecked(True);self.enabled.setToolTip("Untick to pause the waterfall and keep the current picture")
        self.pick=QtWidgets.QComboBox();self.pick.addItem("Follow main window channel",-1)
        for i in range(owner.table.rowCount()):self.pick.addItem(f"CH{i+1:03d}",i)
        clear=QtWidgets.QPushButton("Clear");clear.clicked.connect(self.clear);bar.addWidget(self.enabled);bar.addWidget(QtWidgets.QLabel("Channel"));bar.addWidget(self.pick,1);bar.addWidget(clear);l.addLayout(bar)
        self.label=QtWidgets.QLabel("Waiting for FFT");l.addWidget(self.label);self.image=pg.ImageView();l.addWidget(self.image)
        self.timer=QtCore.QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(200)
    def clear(self):
        self.rows=[];self.last=None
    def tick(self):
        if not self.isVisible() or self.owner.displayed is None or not self.enabled.isChecked():return
        f,r,*_=self.owner.displayed;c=self.pick.currentData();c=self.owner.channel.currentIndex() if c in (None,-1) else c;a=r["amplitude"]
        if a is None or not 0<=c<len(a):return
        key=(f.run,c,len(r["frequency"]),f.fs)
        if key!=self.key:self.rows=[];self.key=key;self.last=None
        if f.seq==self.last:return
        self.last=f.seq;self.rows.append(a[c].copy());self.rows=self.rows[-100:]
        self.image.setImage(np.asarray(self.rows).T,autoLevels=True,autoRange=False);self.label.setText(f"CH{c+1:03d} | frequency bins (Δf {r['frequency'][1]:g} Hz) × latest {len(self.rows)} displayed spectra")

def batch_sine_report(pages,pdf=None,parent=None):
    """One page per selected recorded channel; render only one plot at a time."""
    printer=QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.PrinterMode.HighResolution)
    printer.setPageOrientation(QtGui.QPageLayout.Orientation.Landscape)
    if pdf:printer.setOutputFormat(QtPrintSupport.QPrinter.OutputFormat.PdfFormat);printer.setOutputFileName(str(pdf))
    elif QtPrintSupport.QPrintDialog(printer,parent).exec()!=QtWidgets.QDialog.DialogCode.Accepted:return 0
    painter=QtGui.QPainter()
    if not painter.begin(printer):raise OSError("Unable to open report printer")
    count=0
    try:
        for title,f,ch in pages:
            if count and not printer.newPage():raise OSError("Unable to add report page")
            rect=printer.pageRect(QtPrintSupport.QPrinter.Unit.DevicePixel);painter.save();painter.translate(rect.left(),rect.top());painter.scale(rect.width()/1200,rect.height()/800)
            painter.setFont(QtGui.QFont("Segoe UI",12));painter.setPen(QtGui.QColor("#12263e"));painter.drawText(QtCore.QRectF(24,6,1152,45),QtCore.Qt.AlignmentFlag.AlignLeft,title)
            for i,(label,keys) in enumerate([("Filtered and overall RMS",("fundamental_rms","broadband_rms")),("Relative phase (rad)",("phase_rad",)),("Transmissibility",("transmissibility",))]):
                plot=pg.PlotWidget(background="w");plot.resize(1100,230);plot.setTitle(label);plot.setLabel("bottom","Frequency",units="Hz");plot.addLegend();plot.showGrid(x=True,y=True)
                try:
                    for j,k in enumerate(keys):plot.plot(f,ch[k],name=k,pen=pg.intColor(j,max(2,len(keys))))
                    plot.plotItem.vb.autoRange();im=QtGui.QImage.fromData(image_bytes(plot),"PNG")
                    if im.isNull():raise OSError("Unable to render report graph")
                    painter.drawImage(QtCore.QRectF(35,48+i*245,1130,235),im)
                finally:plot.close();plot.deleteLater()
            painter.restore();count+=1
    finally:painter.end()
    return count
