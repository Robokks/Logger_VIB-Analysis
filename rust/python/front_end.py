"""Software front-end diagnostics, not NI self-test or driver isolation."""
from PySide6 import QtCore,QtWidgets
from run_data import diagnose,isolate_rows
class FrontEndDialog(QtWidgets.QDialog):
    def __init__(self,w):
        super().__init__(w);self.w=w;self.setWindowTitle("Front-end signal diagnostics");self.resize(940,630)
        l=QtWidgets.QVBoxLayout(self);info=QtWidgets.QLabel("Checks the last received engineering-unit block. Thresholds are engineering values, not NI hardware limits. Physical module self-test, IEPE/TEDS and driver isolation are unavailable.");info.setWordWrap(True);l.addWidget(info)
        bar=QtWidgets.QHBoxLayout();l.addLayout(bar)
        self.limit=QtWidgets.QDoubleSpinBox();self.limit.setDecimals(6);self.limit.setRange(.000001,1e9);self.limit.setValue(10)
        self.flat=QtWidgets.QDoubleSpinBox();self.flat.setDecimals(6);self.flat.setRange(0,1e6);self.flat.setValue(.000001)
        for name,v in (("Absolute limit",self.limit),("Flat span",self.flat)):bar.addWidget(QtWidgets.QLabel(name));bar.addWidget(v)
        b=QtWidgets.QPushButton("Refresh signal check");bar.addWidget(b);b.clicked.connect(self.update_table)
        self.table=QtWidgets.QTableWidget(160,6);self.table.setHorizontalHeaderLabels(["Isolate","Channel","Capture enabled","Signal status","RMS","Peak-to-peak"]);self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch);l.addWidget(self.table,1)
        for i in range(160):
            item=QtWidgets.QTableWidgetItem();item.setFlags(QtCore.Qt.ItemFlag.ItemIsUserCheckable|QtCore.Qt.ItemFlag.ItemIsEnabled);item.setCheckState(QtCore.Qt.CheckState.Unchecked);self.table.setItem(i,0,item)
            for j in range(1,6):
                x=QtWidgets.QTableWidgetItem(f"CH{i+1:03d}" if j==1 else "—");x.setFlags(x.flags()&~QtCore.Qt.ItemFlag.ItemIsEditable);self.table.setItem(i,j,x)
        row=QtWidgets.QHBoxLayout();l.addLayout(row);self.first=QtWidgets.QSpinBox();self.last=QtWidgets.QSpinBox()
        for x in (self.first,self.last):x.setRange(1,160)
        self.last.setValue(16)
        for name,x in (("Group first CH",self.first),("Last CH",self.last)):row.addWidget(QtWidgets.QLabel(name));row.addWidget(x)
        b=QtWidgets.QPushButton("Select group");b.clicked.connect(self.group);row.addWidget(b)
        b=QtWidgets.QPushButton("Disable checked capture channels");b.clicked.connect(self.isolate);row.addWidget(b)
        self.note=QtWidgets.QLabel("");self.note.setWordWrap(True);l.addWidget(self.note);self.update_table()
    def group(self):
        if self.first.value()>self.last.value():self.note.setText("Invalid group range");return
        for i in range(160):self.table.item(i,0).setCheckState(QtCore.Qt.CheckState.Checked if self.first.value()-1<=i<self.last.value() else QtCore.Qt.CheckState.Unchecked)
    def update_table(self):
        try:
            rows=self.w.channel_rows();data=diagnose(self.w.frame[0].data,self.limit.value(),self.flat.value()) if self.w.frame is not None else []
            for i,row in enumerate(rows):
                self.table.item(i,2).setText("Yes" if row[6]=="1" else "No")
                vals=data[i] if i<len(data) else ("NO DATA",None,None)
                for j,v in enumerate(vals,3):self.table.item(i,j).setText(str(v) if j==3 else "—" if v is None else f"{v:.6g}")
            self.note.setText("Last received block only; check hardware separately. Disconnect before changing capture mask.")
        except ValueError as exc:self.note.setText(str(exc))
    def isolate(self):
        if not self.w.config.isEnabled():self.note.setText("Disconnect before isolating channels.");return
        try:
            ids=[f"CH{i+1:03d}" for i in range(160) if self.table.item(i,0).checkState()==QtCore.Qt.CheckState.Checked]
            self.w.config.put(isolate_rows(self.w.channel_rows(),ids));self.update_table();self.note.setText(f"{len(ids)} capture channels disabled; physical source unchanged.")
        except ValueError as exc:self.note.setText(str(exc))
