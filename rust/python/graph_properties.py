"""Display-only graph settings and graph-local cursors."""
import copy,math
import numpy as np
from PySide6 import QtCore,QtGui,QtWidgets
import pyqtgraph as pg
class FormattedAxis(pg.AxisItem):
    def __init__(self,*a,**k):
        self.number_format="Auto"
        super().__init__(*a,**k)
        self.enableAutoSIPrefix(False)
    def tickStrings(self,values,scale,spacing):
        if self.logMode:return super().tickStrings(values,scale,spacing)
        if self.number_format=="Auto":
            step=abs(spacing)
            if not step:return [f"{v:g}" for v in values]
            digits=max(0,1-int(math.floor(math.log10(step))))
            def label(v):
                if abs(v)<step*1e-8:return "0"
                if abs(v)>=1e6 or abs(v)<1e-6:
                    return format(v,f".{max(3,math.ceil(math.log10(abs(v)/step))+2)}g")
                text=f"{v:.{digits}f}"
                return text.rstrip("0").rstrip(".") if digits else text
            return [label(v) for v in values]
        return [format(v*scale,{"Fixed 3":".3f","Scientific":".3e"}[self.number_format]) for v in values]
def defaults():
    def axis():return {"mode":"Default","auto":True,"min":0.,"max":1.,"label":"","unit":"","format":"Auto"}
    return {"title":"","background":"","grid":True,"legend":False,"x":axis(),"y":axis(),"plots":{},"cursors":[{"enabled":False,"peak":False,"x":0.},{"enabled":False,"peak":False,"x":1.}]}
def validated(s):
    q=defaults()
    if not isinstance(s,dict):raise ValueError("Invalid graph")
    for k in ("title","background"):
        v=s.get(k,q[k])
        if not isinstance(v,str) or len(v)>300:raise ValueError(k)
        q[k]=v
    if q["background"] and not QtGui.QColor(q["background"]).isValid():raise ValueError("Invalid background")
    for k in ("grid","legend"):
        if type(s.get(k,q[k])) is not bool:raise ValueError(k)
        q[k]=s.get(k,q[k])
    for k in ("x","y"):
        a=s.get(k,{})
        if not isinstance(a,dict):raise ValueError(k)
        q[k].update({n:a[n] for n in q[k] if n in a});a=q[k]
        if a["mode"] not in (["Default","Linear","Log"]+(["dB"] if k=="y" else [])):raise ValueError("Invalid scale")
        if type(a["auto"]) is not bool or a["format"] not in ("Auto","Fixed 3","Scientific"):raise ValueError("Invalid axis")
        for n in ("label","unit"):
            if not isinstance(a[n],str) or len(a[n])>150:raise ValueError(n)
        for n in ("min","max"):
            a[n]=float(a[n])
            if not math.isfinite(a[n]) or abs(a[n])>1e100:raise ValueError("Nonfinite bounds")
        if not a["auto"] and (a["max"]<=a["min"] or (a["mode"]=="Log" and a["min"]<=0)):raise ValueError("Invalid manual range")
    p=s.get("plots",{})
    if not isinstance(p,dict) or len(p)>200:raise ValueError("Invalid plots")
    for k,v in p.items():
        if not isinstance(k,str) or len(k)>100 or not isinstance(v,dict):raise ValueError("Invalid plot")
        name=v.get("name","");color=v.get("color","");width=float(v.get("width",1.3));style=v.get("style","Solid");visible=v.get("visible",True)
        if not isinstance(name,str) or len(name)>150 or not isinstance(color,str) or (color and not QtGui.QColor(color).isValid()) or not .5<=width<=8 or style not in ("Solid","Dash","Dot","Dash-dot") or type(visible) is not bool:raise ValueError("Invalid plot style")
        q["plots"][k]={"name":name,"color":color,"width":width,"style":style,"visible":visible}
    c=s.get("cursors",q["cursors"])
    if not isinstance(c,list) or len(c)!=2:raise ValueError("Two cursor slots required")
    for i,v in enumerate(c):
        if not isinstance(v,dict) or type(v.get("enabled")) is not bool or type(v.get("peak")) is not bool:raise ValueError("Invalid cursor")
        x=float(v.get("x",0))
        if not math.isfinite(x):raise ValueError("Invalid cursor position")
        q["cursors"][i]={"enabled":v["enabled"],"peak":v["peak"],"x":x}
    return q
class GraphManager(QtCore.QObject):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.settings={};self.items={};self.dialog=None;self.active=None
    def register(self,p,key):
        self.items[p]={"key":key,"curves":{},"lines":[],"legend_sig":None,"readout":None,"base_title":key,"base_labels":[p.getAxis("bottom").labelText,p.getAxis("left").labelText]}
        p.setMenuEnabled(False);p.viewport().installEventFilter(self);p.setToolTip("Right-click or double-click for Graph Properties");self.active=p
    def unregister(self,p):
        if self.dialog and self.dialog.plot is p:self.dialog.close()
        self.items.pop(p,None)
        if self.active is p:self.active=None
    def set_key(self,p,key):
        z=self.items[p]
        if z["key"]!=key:z["key"]=key;z["legend_sig"]=None
    def eventFilter(self,obj,e):
        if e.type()==QtCore.QEvent.Type.MouseButtonDblClick or (e.type()==QtCore.QEvent.Type.MouseButtonPress and e.button()==QtCore.Qt.MouseButton.RightButton):
            for p in self.items:
                if p.viewport() is obj:self.active=p;self.open(p);return True
        return super().eventFilter(obj,e)
    def config(self,p):
        z=self.items[p];s=self.settings.get(z["key"])
        if s is not None:return s
        s=defaults();s["legend"]=z.get("base_legend",False);return s
    def base_labels(self,p):
        self.items[p]["base_labels"]=[p.getAxis("bottom").labelText,p.getAxis("left").labelText]
    def forget(self,p,line):
        if p in self.items:self.items[p]["curves"].pop(line,None)
    def clear_data(self):
        for z in self.items.values():
            z["curves"].clear();z["legend_sig"]=None
            for line in z["lines"]:line.hide()
            if z["readout"] is not None:z["readout"].hide()
    def data(self,p,line,x,y,key,name="",spectrum=False,power=False,channel=None,**kw):
        z=self.items[p];prior=z["curves"].get(line);dynamic=z.get("dynamic") or z["key"].startswith("Grid ") or p in (self.owner.wave,self.owner.spec)
        base=line.opts.get("pen") if prior is None or dynamic else prior["base_pen"]
        y=np.asarray(y);level=False
        if channel is not None and spectrum:
            # Display-only channel filter: apply its magnitude response to the analysed spectrum.
            g=self.owner.filter_gain(x,power,channel)
            if g is not None and len(g)==len(y):y=y*g
        if channel is not None:
            # Display-only acceleration unit conversion; the source data are never modified.
            converted=self.owner.graph_scale(channel,"psd" if power else "amp" if spectrum else "time")
            if converted is not None:y=y*converted[0];level=converted[1] and spectrum
        z["curves"][line]={"x":np.asarray(x),"y":y,"key":key,"name":name or key,"spectrum":spectrum,"power":power,"kw":kw,"base_pen":base,"level":level}
        self.draw(p,line,z["curves"][line])
    def draw(self,p,line,r):
        s=self.config(p);a=s["plots"].get(r["key"],{});mode=s["y"]["mode"]
        db=mode=="dB" or r.get("level",False) or (mode=="Default" and r["spectrum"] and self.owner.db.isChecked())
        y=r["y"]
        if db:y=(10 if r["power"] else 20)*np.log10(np.maximum(y if r["power"] else np.abs(y),1e-30))
        if a:
            pen=r["base_pen"];base=pg.mkPen(pen).color() if pen is not None else QtGui.QColor("#1769d2")
            style={"Solid":QtCore.Qt.PenStyle.SolidLine,"Dash":QtCore.Qt.PenStyle.DashLine,"Dot":QtCore.Qt.PenStyle.DotLine,"Dash-dot":QtCore.Qt.PenStyle.DashDotLine}[a["style"]]
            line.setPen(pg.mkPen(a["color"] or base,width=a["width"],style=style))
        elif r["base_pen"] is not None:line.setPen(r["base_pen"])
        line.setVisible(a.get("visible",True));line.setData(r["x"],y,**r["kw"])
    def refresh_all(self):
        for p in tuple(self.items):
            if p.isVisible():self.refresh(p)
    def refresh(self,p,force=False):
        if p not in self.items:return
        z=self.items[p];s=self.config(p);custom=z["key"] in self.settings
        if not custom:
            if not force:return
            # A loaded layout may omit a formerly customized graph.
            p.setTitle(z["base_title"]);self.owner.style_plot(p);p.showGrid(x=True,y=True,alpha=.16)
            for idx,side in enumerate(("bottom","left")):
                axis=p.getAxis(side);axis.number_format="Auto";axis.setLabel(z["base_labels"][idx]);axis.picture=None;axis.update()
            for line,r in z["curves"].items():
                if line in p.plotItem.listDataItems():self.draw(p,line,r)
            for line in z["lines"]:line.hide()
            if z["readout"] is not None:z["readout"].hide()
            if p.plotItem.legend is not None:p.plotItem.legend.setVisible(s["legend"])
            return
        fg="#b8cbe0" if self.owner.dark else "#42566e"
        p.setBackground(s["background"] or ("#192739" if self.owner.dark else "#ffffff"));p.showGrid(x=s["grid"],y=s["grid"],alpha=.16)
        p.setTitle(s["title"] or z["base_title"],color=fg,size="11pt")
        xlog=s["x"]["mode"]=="Log" or (s["x"]["mode"]=="Default" and p.plotItem.ctrl.logXCheck.isChecked());ylog=s["y"]["mode"]=="Log"
        p.setLogMode(x=xlog,y=ylog)
        for idx,(k,side,lg) in enumerate((("x","bottom",xlog),("y","left",ylog))):
            a=s[k];axis=p.getAxis(side)
            label=a["label"] or z["base_labels"][idx]
            if k=="y" and a["mode"]=="dB" and not a["label"]:label="dB re 1 unit²/Hz" if any(r["power"] for r in z["curves"].values()) else "dB re 1 unit"
            axis.setLabel(text=label,units=a["unit"],color=fg)
            if axis.number_format!=a["format"]:axis.number_format=a["format"];axis.picture=None;axis.update()
            if not a["auto"] and (not lg or a["min"]>0):
                lo,hi=(math.log10(a["min"]),math.log10(a["max"])) if lg else (a["min"],a["max"])
                p.setRange(xRange=(lo,hi) if idx==0 else None,yRange=(lo,hi) if idx==1 else None,padding=0)
            elif force or a["mode"]!="Default":p.enableAutoRange(axis=idx)
        if force:
            for line,r in list(z["curves"].items()):
                if line in p.plotItem.listDataItems():self.draw(p,line,r)
        current=[(l,r) for l,r in z["curves"].items() if l in p.plotItem.listDataItems() and l.isVisible() and l.xData is not None and len(l.xData)]
        sig=tuple((id(l),s["plots"].get(r["key"],{}).get("name") or r["name"]) for l,r in current) if s["legend"] else ()
        if sig!=z["legend_sig"] or force:
            legend=p.plotItem.legend
            if legend is None and s["legend"]:legend=p.addLegend()
            if legend is not None:
                legend.clear();legend.setVisible(s["legend"])
                for (l,_),(_,name) in zip(current,sig):legend.addItem(l,name)
            z["legend_sig"]=sig
        self.update_cursors(p,current)
    def update_cursors(self,p,current=None):
        z=self.items[p];s=self.config(p)
        if not z["lines"] and not any(c["enabled"] for c in s["cursors"]):return
        if not z["lines"]:
            for i,color in enumerate(("#d97706","#b450c4")):
                line=pg.InfiniteLine(angle=90,movable=True,pen=pg.mkPen(color,width=1.5),label=f"C{i+1}")
                p.addItem(line,ignoreBounds=True);line.sigPositionChangeFinished.connect(lambda l,i=i,p=p:self.moved(p,i,l));z["lines"].append(line)
            z["readout"]=pg.TextItem("",anchor=(0,0),color="#64748b");p.addItem(z["readout"],ignoreBounds=True)
        if current is None:current=[(l,r) for l,r in z["curves"].items() if l.isVisible() and l in p.plotItem.listDataItems()]
        log=p.plotItem.ctrl.logXCheck.isChecked();read=[];pos=[]
        for i,(line,c) in enumerate(zip(z["lines"],s["cursors"])):
            line.setVisible(c["enabled"])
            if not c["enabled"]:continue
            x=c["x"];y=None
            if current:
                _,r=current[0];xs,ys=r["x"],r["y"];valid=np.isfinite(xs)&np.isfinite(ys)
                if log:valid&=xs>0
                ix=np.flatnonzero(valid)
                if len(ix):
                    if c["peak"]:
                        a,b=p.viewRange()[0];a,b=(10**a,10**b) if log else (a,b);near=ix[(xs[ix]>=a)&(xs[ix]<=b)]
                        if len(near):ix=near
                        k=ix[np.argmax(np.abs(ys[ix]))]
                    else:k=ix[np.argmin(np.abs(xs[ix]-x))]
                    x=float(xs[k]);y=float(ys[k])
            line.setValue(math.log10(max(x,1e-30)) if log else x);pos.append((x,y));read.append(f"C{i+1}: x={x:.5g}"+(f" raw y={y:.5g}" if y is not None else ""))
        if len(pos)==2:read.append(f"Δx={pos[1][0]-pos[0][0]:.5g}"+(f" Δy={pos[1][1]-pos[0][1]:.5g}" if all(v[1] is not None for v in pos) else ""))
        z["readout"].setText("   ".join(read));z["readout"].setColor("#b8cbe0" if self.owner.dark else "#42566e")
        x,y=p.viewRange();z["readout"].setPos(x[0]+.03*(x[1]-x[0]),y[1]-.03*(y[1]-y[0]));z["readout"].setVisible(bool(read))
    def moved(self,p,i,line):
        s=self.config(p);s["cursors"][i]["x"]=10**line.value() if p.plotItem.ctrl.logXCheck.isChecked() else float(line.value());s["cursors"][i]["peak"]=False;self.settings[self.items[p]["key"]]=s;self.update_cursors(p)
    def open(self,p):
        if self.dialog and self.dialog.isVisible():self.dialog.raise_();return
        self.active=p;self.dialog=GraphDialog(self,p);self.dialog.show()
    def apply(self,p,s):
        self.settings[self.items[p]["key"]]=validated(s);self.refresh(p,True)
class GraphDialog(QtWidgets.QDialog):
    def __init__(self,manager,p):
        super().__init__(manager.owner);self.manager=manager;self.plot=p;self.setWindowTitle("Graph Properties");self.resize(710,570);self.setModal(False)
        outer=QtWidgets.QVBoxLayout(self);self.tabs=QtWidgets.QTabWidget();outer.addWidget(self.tabs,1);self.error=QtWidgets.QLabel("");outer.addWidget(self.error)
        B=QtWidgets.QDialogButtonBox.StandardButton;self.buttons=QtWidgets.QDialogButtonBox(B.Ok|B.Apply|B.Cancel|B.Reset);outer.addWidget(self.buttons)
        self.buttons.button(B.Apply).clicked.connect(self.apply_changes);self.buttons.accepted.connect(self.accept_changes);self.buttons.rejected.connect(self.reject);self.buttons.button(B.Reset).clicked.connect(self.reset_fields)
        self.build(copy.deepcopy(manager.config(p)))
    def combo(self,values,current):
        w=QtWidgets.QComboBox();w.addItems(values);w.setCurrentText(current);return w
    def check(self,value):
        w=QtWidgets.QCheckBox();w.setChecked(value);return w
    def edit(self,v):return QtWidgets.QLineEdit(str(v))
    def tab(self,name):
        p=QtWidgets.QWidget();l=QtWidgets.QVBoxLayout(p);self.tabs.addTab(p,name);return l
    def color_button(self,value):
        b=QtWidgets.QPushButton(value or "Default");b.value=value
        def choose():
            c=QtWidgets.QColorDialog.getColor(QtGui.QColor(b.value or "#1769d2"),self)
            if c.isValid():b.value=c.name();b.setText(b.value);b.setStyleSheet(f"border-left:8px solid {b.value}")
        b.clicked.connect(choose);return b
    def build(self,s):
        while self.tabs.count():
            p=self.tabs.widget(0);self.tabs.removeTab(0);p.deleteLater()
        l=self.tab("General");f=QtWidgets.QFormLayout();l.addLayout(f);self.title=self.edit(s["title"]);self.title.setPlaceholderText("Automatic title");self.background=self.color_button(s["background"]);self.grid=self.check(s["grid"]);self.legend=self.check(s["legend"])
        for k,w in (("Title",self.title),("Background",self.background),("Grid",self.grid),("Legend",self.legend)):f.addRow(k,w)
        l.addStretch();l=self.tab("Scales");self.axes={};row=QtWidgets.QHBoxLayout();l.addLayout(row)
        for k in ("x","y"):
            a=s[k];g=QtWidgets.QGroupBox(k.upper()+" axis");f=QtWidgets.QFormLayout(g);row.addWidget(g)
            fields={"mode":self.combo(["Default","Linear","Log"]+(["dB"] if k=="y" else []),a["mode"]),"auto":self.check(a["auto"]),"min":self.edit(a["min"]),"max":self.edit(a["max"]),"label":self.edit(a["label"]),"unit":self.edit(a["unit"]),"format":self.combo(["Auto","Fixed 3","Scientific"],a["format"])}
            for n,w in fields.items():f.addRow(n.capitalize(),w)
            self.axes[k]=fields
        l.addStretch();l=self.tab("Plots");self.rows=[]
        table=QtWidgets.QTableWidget(0,6);table.setHorizontalHeaderLabels(["Plot / channel","Visible","Name","Colour","Width","Style"]);table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch);l.addWidget(table)
        entries={r["key"]:r["name"] for r in self.manager.items[self.plot]["curves"].values()}
        if self.plot in (self.manager.owner.wave,self.manager.owner.spec) or self.manager.items[self.plot]["key"].startswith("Grid "):
            for i in range(self.manager.owner.channels):entries.setdefault(f"CH{i+1:03d}",self.manager.owner.names[i])
        if not entries:entries={"plot":"Plot"}
        for k,name in entries.items():
            a=s["plots"].get(k,{"visible":True,"name":"","color":"","width":1.3,"style":"Solid"});i=table.rowCount();table.insertRow(i)
            item=QtWidgets.QTableWidgetItem(k);item.setFlags(item.flags()&~QtCore.Qt.ItemFlag.ItemIsEditable);table.setItem(i,0,item)
            vis=self.check(a["visible"]);nm=self.edit(a["name"]);nm.setPlaceholderText(name);co=self.color_button(a["color"]);width=QtWidgets.QDoubleSpinBox();width.setRange(.5,8);width.setSingleStep(.25);width.setValue(a["width"]);style=self.combo(["Solid","Dash","Dot","Dash-dot"],a["style"])
            for j,w in enumerate((vis,nm,co,width,style),1):table.setCellWidget(i,j,w)
            self.rows.append((k,vis,nm,co,width,style))
        l=self.tab("Cursors");self.cursor_rows=[]
        for i,c in enumerate(s["cursors"]):
            g=QtWidgets.QGroupBox(f"Cursor {i+1}");f=QtWidgets.QFormLayout(g);en=self.check(c["enabled"]);peak=self.check(c["peak"]);x=self.edit(c["x"]);f.addRow("Add / show",en);f.addRow("Snap to peak in view",peak);f.addRow("X position",x);l.addWidget(g);self.cursor_rows.append((en,peak,x))
        self.readout=QtWidgets.QLabel("Readout and ΔX / ΔY appear in the graph after Apply.");self.readout.setWordWrap(True);l.addWidget(self.readout);l.addStretch()
    def collect(self):
        s={"title":self.title.text(),"background":self.background.value,"grid":self.grid.isChecked(),"legend":self.legend.isChecked(),"plots":{},"cursors":[]}
        for k,fields in self.axes.items():s[k]={n:w.currentText() if isinstance(w,QtWidgets.QComboBox) else w.isChecked() if isinstance(w,QtWidgets.QCheckBox) else w.text() for n,w in fields.items()}
        for k,vis,nm,co,width,style in self.rows:s["plots"][k]={"visible":vis.isChecked(),"name":nm.text(),"color":co.value,"width":width.value(),"style":style.currentText()}
        for en,peak,x in self.cursor_rows:s["cursors"].append({"enabled":en.isChecked(),"peak":peak.isChecked(),"x":x.text()})
        return validated(s)
    def apply_changes(self):
        try:
            self.manager.apply(self.plot,self.collect());self.error.setText("")
            r=self.manager.items[self.plot]["readout"]
            if r:self.readout.setText(r.toPlainText() or "No active cursors")
            return True
        except (ValueError,TypeError,OverflowError) as e:self.error.setText(str(e));return False
    def accept_changes(self):
        if self.apply_changes():self.accept()
    def reset_fields(self):
        s=defaults();s["legend"]=self.manager.items[self.plot].get("base_legend",False);self.build(s);self.error.setText("Defaults staged. Apply or OK to restore.")
