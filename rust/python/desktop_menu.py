"""Desktop menu actions and versioned display layout."""
import csv,json,os,pathlib,tempfile
from PySide6 import QtCore,QtGui,QtWidgets
from graph_properties import validated
class DesktopMenus:
    def __init__(self,w):
        self.w=w;self.actions={};bar=w.menuBar()
        def add(m,k,label,shortcut,fn,check=False):
            a=QtGui.QAction(label,w);a.setCheckable(check);a.setShortcut(QtGui.QKeySequence(shortcut));a.triggered.connect(lambda checked=False:fn());m.addAction(a);self.actions[k]=a;return a
        m=bar.addMenu("&File")
        add(m,"open","Open layout…","Ctrl+O",self.open_layout);add(m,"save","Save layout…","Ctrl+S",self.save_layout);m.addSeparator()
        add(m,"csv","Export graph CSV…","Ctrl+E",lambda:self.export(False));add(m,"image","Export graph image…","Ctrl+Shift+E",lambda:self.export(True));m.addSeparator();add(m,"exit","Exit","Alt+F4",w.close)
        m=bar.addMenu("&Setup");add(m,"acquisition","Acquisition setup","Ctrl+1",lambda:w.nav.setCurrentIndex(4));add(m,"channels","Channel setup","Ctrl+2",lambda:w.nav.setCurrentIndex(5))
        m=bar.addMenu("Ac&quisition");add(m,"connect","Connect","F5",w.connect_source);add(m,"disconnect","Disconnect","Shift+F5",w.disconnect_source);m.addSeparator()
        add(m,"verify","Verify all channels","Ctrl+F5",w.verify_all);add(m,"arm_event","Arm recording","Ctrl+F6",w.arm_event);add(m,"fire_event","Manual trigger","F6",w.fire_event);add(m,"cancel_event","Stop recording","Shift+F6",w.cancel_event)
        m=bar.addMenu("&Analysis")
        for i,name in enumerate(("Live / FFT","Random / FRF","Swept sine","Transient / SRS")):add(m,f"mode{i}",name,f"Ctrl+{i+3}",lambda i=i:self.analysis(i))
        m=bar.addMenu("&View");add(m,"theme","Toggle light / dark","Ctrl+T",lambda:w.theme.setCurrentIndex(1-w.theme.currentIndex()));add(m,"overlay","Overlay","Ctrl+Shift+0",lambda:w.layout_mode.setCurrentText("Overlay"))
        for i,n in enumerate((1,4,8,16),1):add(m,f"grid{n}",f"{n} plot grid",f"Ctrl+Shift+{i}",lambda n=n:self.grid(n))
        self.panel=add(m,"panel","Channel panel","Ctrl+P",self.toggle_panel,True);self.panel.setChecked(True);add(m,"properties","Graph properties…","Ctrl+G",self.properties)
        add(m,"plot_review","Plot review / peak reports…","Ctrl+Shift+R",lambda:self.review(False));add(m,"waterfall","Live waterfall…","Ctrl+W",lambda:self.review(True));add(m,"runs","Recorded runs / interchange…","Ctrl+Shift+O",lambda:self.open_tool("RunReview"));add(m,"calibration","Reference calibration…","Ctrl+Shift+C",lambda:self.open_tool("CalibrationDialog"));add(m,"front_end","Front-end signal diagnostics…","Ctrl+Shift+D",self.front_end);add(m,"offline","Offline analysis…","Ctrl+Shift+A",self.offline);m=bar.addMenu("&Help");add(m,"about","About","F1",self.about);self.sync(False)
    def front_end(self):
        from front_end import FrontEndDialog
        dialog=FrontEndDialog(self.w);dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose);dialog.show()
    def offline(self):
        from offline_review import OfflineReview
        dialog=OfflineReview(self.w);dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose);dialog.show()
    def open_tool(self,name):
        import run_review
        dialog=getattr(run_review,name)(self.w);dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose);dialog.show()
    def review(self,waterfall):
        from display_workbench import PlotReview,Waterfall
        dialog=(Waterfall if waterfall else PlotReview)(self.w);dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose);dialog.show()
    def sync(self,running):
        self.actions["connect"].setEnabled(not running);self.actions["disconnect"].setEnabled(running)
    def analysis(self,i):
        self.w.nav.setCurrentIndex(i);self.w.analysis.setCurrentIndex(i)
    def grid(self,n):
        self.w.nav.setCurrentIndex(0);self.w.grid_size.setCurrentText(str(n));self.w.layout_mode.setCurrentText("Grid")
    def toggle_panel(self):self.w.channel_panel.setVisible(self.panel.isChecked())
    def graph(self):
        p=self.w.graphs.active
        if p is not None and p.isVisible():return p
        available=[p for p in self.w.plots if p.isVisible()]
        if not available:self.w.note.setText("Open an analysis workspace with graphs first.");return None
        if len(available)==1:return available[0]
        names=[self.w.graphs.items[p]["key"] for p in available];name,ok=QtWidgets.QInputDialog.getItem(self.w,"Select graph","Graph",names,0,False)
        return available[names.index(name)] if ok else None
    def properties(self):
        p=self.graph()
        if p:self.w.graphs.open(p)
    def write_csv(self,p,path):
        with open(path,"w",encoding="utf-8",newline="") as f:
            wr=csv.writer(f);wr.writerow(["graph","plot","x","y_raw"])
            for line,r in self.w.graphs.items[p]["curves"].items():
                if line not in p.plotItem.listDataItems() or not line.isVisible() or line.xData is None or not len(line.xData):continue
                for x,y in zip(r["x"],r["y"]):wr.writerow([self.w.graphs.items[p]["key"],r["key"],x,y])
    def export(self,image):
        p=self.graph()
        if not p:return
        path,_=QtWidgets.QFileDialog.getSaveFileName(self.w,"Export graph","graph.png" if image else "graph.csv","PNG (*.png)" if image else "CSV (*.csv)")
        if path:
            try:
                if image:
                    if not p.grab().save(path,"PNG"):raise OSError("Unable to export graph image")
                else:self.write_csv(p,path)
                self.w.note.setText("Graph exported.")
            except OSError as e:self.w.note.setText(str(e))
    def layout(self):
        w=self.w
        return {"version":1,"theme":w.theme.currentText(),"page":w.nav.currentIndex(),"view":w.layout_mode.currentText(),"grid":w.grid_size.currentText(),"domain":w.grid_domain.currentText(),"selected":w.selected() if w.channels else (w.saved_selection if w.saved_selection is not None else [0]),"focus":max(0,w.channel.currentIndex()),"panel":self.panel.isChecked(),"spectrum":{"low":w.range_low.value(),"high":w.range_high.value(),"db":w.db.isChecked(),"log":w.logfreq.isChecked()},"graph_units":w.graph_units.currentIndex(),"hover_preview":w.hover_preview.isChecked(),"filter":{"kind":w.filter_spec.kind,"f1":w.filter_spec.f1,"f2":w.filter_spec.f2,"order":w.filter_spec.order,"channels":list(w.filter_spec.channels)},"graphs":w.graphs.settings}
    def write_layout(self,path):
        p=pathlib.Path(path);f=tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=p.parent,delete=False)
        try:
            with f:json.dump(self.layout(),f,indent=2,allow_nan=False)
            os.replace(f.name,p)
        finally:
            if os.path.exists(f.name):os.unlink(f.name)
    def read_layout(self,path):
        p=pathlib.Path(path)
        if p.stat().st_size>2_000_000:raise ValueError("Layout file too large")
        self.apply_layout(json.loads(p.read_text(encoding="utf-8")))
    def apply_layout(self,d):
        w=self.w
        if not isinstance(d,dict) or d.get("version")!=1:raise ValueError("Unsupported layout version")
        for k,allowed in (("theme",["Light","Dark"]),("view",["Overlay","Grid"]),("grid",["1","4","8","16"]),("domain",["Time waveform","FFT"])):
            if d.get(k) not in allowed:raise ValueError(k)
        sel=d["selected"];page=d["page"];focus=d["focus"];s=d["spectrum"]
        if not isinstance(sel,list) or len(sel)>160 or not all(type(x) is int and 0<=x<160 for x in sel) or type(page) is not int or not 0<=page<7 or type(focus) is not int or not 0<=focus<160:raise ValueError("Invalid selection")
        if not 0<=float(s["low"])<float(s["high"])<=500000 or type(s["db"]) is not bool or type(s["log"]) is not bool or type(d["panel"]) is not bool:raise ValueError("Invalid range")
        hover=d.get("hover_preview",False)
        if type(hover) is not bool:raise ValueError("Invalid hover preview")
        units=d.get("graph_units",0)
        if type(units) is not int or not 0<=units<w.graph_units.count():raise ValueError("Invalid graph units")
        import live_filter
        fd=d.get("filter",{"kind":"Off"})
        if not isinstance(fd,dict):raise ValueError("Invalid filter")
        base=live_filter.Spec()
        try:
            filt=live_filter.validate(live_filter.Spec(fd.get("kind","Off"),float(fd.get("f1",base.f1)),float(fd.get("f2",base.f2)),fd.get("order",base.order),tuple(fd.get("channels",()))))
        except (TypeError,ValueError) as exc:raise ValueError("Invalid filter") from exc
        if not isinstance(d["graphs"],dict) or len(d["graphs"])>100:raise ValueError("Invalid graphs")
        g={k:validated(v) for k,v in d["graphs"].items() if isinstance(k,str) and len(k)<=200}
        w.graph_units.setCurrentIndex(units);w.hover_preview.setChecked(hover);w.set_filter(filt);w.graphs.settings=g;w.saved_selection=sel;w.theme.setCurrentText(d["theme"]);w.nav.setCurrentIndex(page);w.layout_mode.setCurrentText(d["view"]);w.grid_size.setCurrentText(d["grid"]);w.grid_domain.setCurrentText(d["domain"])
        w.range_low.setValue(float(s["low"]));w.range_high.setValue(float(s["high"]));w.db.setChecked(s["db"]);w.logfreq.setChecked(s["log"]);self.panel.setChecked(d["panel"]);self.toggle_panel()
        w.selection_busy=True
        for i in range(w.table.rowCount()):w.table.item(i,0).setCheckState(QtCore.Qt.CheckState.Checked if i in sel else QtCore.Qt.CheckState.Unchecked)
        w.selection_busy=False
        if w.channels:w.channel.setCurrentIndex(min(focus,w.channels-1))
        w.selection_changed();w.range_changed()
        for p in w.plots:w.graphs.refresh(p,True)
    def save_layout(self):
        path,_=QtWidgets.QFileDialog.getSaveFileName(self.w,"Save layout","vibration-layout.json","Layout (*.json)")
        if path:
            try:self.write_layout(path);self.w.note.setText("Layout saved.")
            except (OSError,ValueError) as e:self.w.note.setText(str(e))
    def open_layout(self):
        path,_=QtWidgets.QFileDialog.getOpenFileName(self.w,"Open layout","","Layout (*.json)")
        if path:
            try:self.read_layout(path);self.w.note.setText("Layout loaded.")
            except (OSError,ValueError,TypeError,KeyError) as e:self.w.note.setText(str(e))
    def about(self):
        QtWidgets.QMessageBox.about(self.w,"About Vibration DAS","Vibration DAS — general-purpose waveform and vibration analysis workstation.\nWindows x64 Rust DSP + Python Qt.\nTCP simulation; physical acquisition not qualified.")
