"""Large live copy of one graph, in its own window. Several can be open together."""
import pyqtgraph as pg
from PySide6 import QtCore,QtWidgets
from graph_properties import FormattedAxis
class EnlargedGraph(QtWidgets.QWidget):
    def __init__(self,owner,source):
        super().__init__(owner,QtCore.Qt.WindowType.Window);self.owner=owner;self.source=source;self.curves=[];self.shown=None;self.x_range=None
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        layout=QtWidgets.QVBoxLayout(self);layout.setContentsMargins(6,6,6,6)
        self.plot=pg.PlotWidget(axisItems={"bottom":FormattedAxis(orientation="bottom"),"left":FormattedAxis(orientation="left")});layout.addWidget(self.plot)
        self.plot.showGrid(x=True,y=True,alpha=.2);self.legend=self.plot.addLegend();self.legend.setColumnCount(4)
        self.timer=QtCore.QTimer(self);self.timer.timeout.connect(self.refresh);self.timer.start(150);self.refresh()
    def lines(self):
        z=self.owner.graphs.items[self.source];found=[]
        for line in self.source.plotItem.listDataItems():
            r=z["curves"].get(line)
            if r is not None and line.isVisible() and line.xData is not None and len(line.xData):found.append((line,r["key"]))
        return z,found
    def refresh(self):
        # A grid tile disappears when the grid size changes.
        if self.source not in self.owner.graphs.items:self.close();return
        z,found=self.lines();item=self.source.plotItem
        title=item.titleLabel.text or z["key"];dark=self.owner.dark;fg="#b8cbe0" if dark else "#42566e"
        self.setWindowTitle(title+("" if found else " — no new data"));self.plot.setBackground("#192739" if dark else "#ffffff")
        if not found:return # keep the last curves, for example after switching to another analysis
        self.plot.setTitle(title,color=fg,size="13pt")
        for side in ("bottom","left"):
            axis=self.plot.getAxis(side);axis.setTextPen(fg);axis.setLabel(self.source.getAxis(side).labelText,units=self.source.getAxis(side).labelUnits,color=fg)
        log_x,log_y=item.ctrl.logXCheck.isChecked(),item.ctrl.logYCheck.isChecked();self.plot.setLogMode(x=log_x,y=log_y)
        while len(self.curves)<len(found):self.curves.append(self.plot.plot())
        while len(self.curves)>len(found):self.plot.removeItem(self.curves.pop())
        for copy,(line,key) in zip(self.curves,found):
            copy.setDownsampling(auto=True,method="peak");copy.setPen(line.opts["pen"])
            copy.setData(line.xData,line.yData,symbol=line.opts.get("symbol"),symbolSize=line.opts.get("symbolSize",3),symbolBrush=line.opts.get("symbolBrush"),symbolPen=None)
        names=[key for line,key in found]
        if names!=self.shown:
            self.shown=names;self.legend.clear()
            for copy,name in zip(self.curves,names):self.legend.addItem(copy,name)
        # Follow the source's frequency / time range when it changes; zooming here stays until then.
        x_range=tuple(round(v,6) for v in self.source.viewRange()[0])
        if x_range!=self.x_range:self.x_range=x_range;self.plot.setXRange(*x_range,padding=0)
        if not item.vb.autoRangeEnabled()[1]:self.plot.setYRange(*self.source.viewRange()[1],padding=0)
