"""General-purpose plot review, picked points and batch reporting."""
import csv,pathlib,html,io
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
    import base64
    doc=QtGui.QTextDocument();s="<h1>Vibration analysis plots</h1>"
    for title,plot in plots:
        png=base64.b64encode(image_bytes(plot)).decode()
        s+=f"<h2>{html.escape(title)}</h2><img width='680' src='data:image/png;base64,{png}'/>"
        s+="<table border='1' cellpadding='4'><tr><th>Series</th><th>X</th><th>Y</th></tr>"
        for name,x,y in points.get(title,[]):s+=f"<tr><td>{html.escape(name)}</td><td>{x:.7g}</td><td>{y:.7g}</td></tr>"
        s+="</table>"
    doc.setHtml(s);printer=QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.PrinterMode.HighResolution)
    if pdf:printer.setOutputFormat(QtPrintSupport.QPrinter.OutputFormat.PdfFormat);printer.setOutputFileName(str(pdf))
    elif QtPrintSupport.QPrintDialog(printer,parent).exec()!=QtWidgets.QDialog.DialogCode.Accepted:return False
    doc.print_(printer);return True
def word_report(plots,series,points,path):
    # Word contains editable data tables (bounded) plus full-resolution companion CSV.
    from docx import Document
    from docx.shared import Inches
    doc=Document();doc.add_heading("Vibration analysis plots",0);root=pathlib.Path(path).with_suffix("")
    for i,(title,p) in enumerate(plots):
        doc.add_heading(title,1);doc.add_picture(io.BytesIO(image_bytes(p)),width=Inches(6.3))
        csvpath=root.with_name(root.name+f"_plot_{i+1}.csv")
        with csvpath.open("w",newline="",encoding="utf-8") as f:
            w=csv.writer(f);w.writerow(["series","x","y"])
            for name,x,y in series[title]:
                w.writerows((name,a,b) for a,b in zip(x,y))
        doc.add_paragraph("Full numeric plot data: "+csvpath.name)
        tab=doc.add_table(rows=1,cols=3)
        for c,v in zip(tab.rows[0].cells,["Series","X","Y"]):c.text=v
        for name,x,y in points.get(title,[]):
            for c,v in zip(tab.add_row().cells,[name,f"{x:.7g}",f"{y:.7g}"]):c.text=v
    doc.save(path)
class PlotReview(QtWidgets.QDialog):
    """Snapshot review does not interfere with acquisition or mutate raw files."""
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.setWindowTitle("Plot review and reporting");self.resize(1100,760);self.series={};self.plots={};self.points={};self.markers={}
        l=QtWidgets.QVBoxLayout(self);bar=QtWidgets.QHBoxLayout();l.addLayout(bar)
        self.pick=QtWidgets.QComboBox();bar.addWidget(self.pick,1)
        self.lo=QtWidgets.QDoubleSpinBox();self.hi=QtWidgets.QDoubleSpinBox();self.amin=QtWidgets.QDoubleSpinBox();self.amax=QtWidgets.QDoubleSpinBox()
        for s,v,label in [(self.lo,0,"X min"),(self.hi,10000,"X max"),(self.amin,0,"Y min"),(self.amax,1e9,"Y max")]:
            s.setRange(-1e12,1e12);s.setDecimals(3);s.setValue(v);bar.addWidget(QtWidgets.QLabel(label));bar.addWidget(s)
        self.auto=QtWidgets.QPushButton("Pick peaks");self.clear=QtWidgets.QPushButton("Clear");bar.addWidget(self.auto);bar.addWidget(self.clear)
        self.tabs=QtWidgets.QTabWidget();l.addWidget(self.tabs,3);self.table=QtWidgets.QTableWidget(0,4);self.table.setHorizontalHeaderLabels(["Plot","Series","X","Y"]);self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch);l.addWidget(self.table,1)
        row=QtWidgets.QHBoxLayout();l.addLayout(row)
        for label,fn in [("Print selected",lambda:self.output(False,False)),("Print all",lambda:self.output(True,False)),("PDF selected",lambda:self.output(False,True)),("PDF all",lambda:self.output(True,True)),("Word all + data",self.word)]:
            b=QtWidgets.QPushButton(label);b.clicked.connect(fn);row.addWidget(b)
        self.auto.clicked.connect(self.pick_auto);self.clear.clicked.connect(self.clear_points);self.pick.currentTextChanged.connect(self.select)
        for p,z in list(owner.graphs.items.items()):
            data=[(r["name"],r["x"].copy(),r["y"].copy()) for line,r in z["curves"].items() if line.isVisible() and line in p.plotItem.listDataItems() and line.xData is not None and len(line.xData)]
            if data:self.add_plot(z["key"],data)
    def add_plot(self,title,data):
        if title in self.plots:title+=f" ({len(self.plots)+1})"
        p=pg.PlotWidget(background="w");p.setTitle(title);p.showGrid(x=True,y=True);p.addLegend()
        for i,(name,x,y) in enumerate(data):p.plot(x,y,pen=pg.mkPen(pg.intColor(i,max(1,len(data))),width=1.3),name=name)
        p.scene().sigMouseClicked.connect(lambda ev,t=title:self.manual(t,ev))
        self.plots[title]=p;self.series[title]=data;self.points[title]=[];self.markers[title]=[];self.tabs.addTab(p,title);self.pick.addItem(title)
    def select(self,title):
        if title in self.plots:self.tabs.setCurrentWidget(self.plots[title])
    def add_point(self,title,name,x,y):
        self.points[title].append((name,x,y));p=self.plots[title]
        item=pg.ScatterPlotItem([x],[y],symbol="o",size=9,brush="#e76f51");p.addItem(item);self.markers[title].append(item)
        r=self.table.rowCount();self.table.insertRow(r)
        for j,v in enumerate((title,name,f"{x:.8g}",f"{y:.8g}")):self.table.setItem(r,j,QtWidgets.QTableWidgetItem(v))
    def pick_auto(self):
        title=self.pick.currentText()
        if title not in self.series:return
        try:
            for name,x,y in self.series[title]:
                for a,b in peaks(x,y,self.lo.value(),self.hi.value(),self.amin.value(),self.amax.value())[:50]:self.add_point(title,name,a,b)
        except ValueError as e:QtWidgets.QMessageBox.warning(self,"Peak range",str(e))
    def manual(self,title,event):
        if event.button()!=QtCore.Qt.MouseButton.LeftButton:return
        p=self.plots[title]
        if not p.sceneBoundingRect().contains(event.scenePos()):return
        x=p.plotItem.vb.mapSceneToView(event.scenePos()).x();name,a,b=self.series[title][0];k=int(np.argmin(np.abs(a-x)));self.add_point(title,name,float(a[k]),float(b[k]))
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
    def word(self):
        if not self.plots:return
        path,_=QtWidgets.QFileDialog.getSaveFileName(self,"Word plot report","plots.docx","Word (*.docx)")
        if path:word_report(list(self.plots.items()),self.series,self.points,path)
class Waterfall(QtWidgets.QDialog):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.setWindowTitle("Live FFT waterfall");self.resize(900,580);self.rows=[];self.key=None;self.last=None
        l=QtWidgets.QVBoxLayout(self);self.label=QtWidgets.QLabel("Waiting for FFT");l.addWidget(self.label);self.image=pg.ImageView();l.addWidget(self.image)
        self.timer=QtCore.QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(200)
    def tick(self):
        if not self.isVisible() or self.owner.displayed is None:return
        f,r,*_=self.owner.displayed;c=self.owner.channel.currentIndex();a=r["amplitude"]
        if a is None or not 0<=c<len(a):return
        key=(f.run,c,len(r["frequency"]),f.fs)
        if key!=self.key:self.rows=[];self.key=key;self.last=None
        if f.seq==self.last:return
        self.last=f.seq;self.rows.append(a[c].copy());self.rows=self.rows[-100:]
        self.image.setImage(np.asarray(self.rows).T,autoLevels=True,autoRange=False);self.label.setText(f"CH{c+1:03d} | frequency bins (Δf {r['frequency'][1]:g} Hz) × latest {len(self.rows)} displayed spectra")
