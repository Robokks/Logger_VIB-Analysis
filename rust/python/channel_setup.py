"""Spreadsheet setup helper; preserves original gain/offset column positions."""
import csv,html,io
from PySide6 import QtCore,QtGui,QtWidgets,QtPrintSupport
from acquisition_part1 import HEADER,defaults,validate,parse,load,save
class ChannelTable(QtWidgets.QTableWidget):
    error=QtCore.Signal(str)
    def value(self,i,j):
        x=self.item(i,j)
        return str(int(x.checkState()==QtCore.Qt.CheckState.Checked)) if j==6 else x.text()
    def rows(self):return validate([[self.value(i,j) for j in range(8)] for i in range(160)])
    def put(self,rows):
        for i,r in enumerate(validate(rows)):
            for j,v in enumerate(r):
                x=self.item(i,j)
                if x is None:x=QtWidgets.QTableWidgetItem();self.setItem(i,j,x)
                if j==6:
                    x.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled|QtCore.Qt.ItemFlag.ItemIsSelectable|QtCore.Qt.ItemFlag.ItemIsUserCheckable);x.setCheckState(QtCore.Qt.CheckState.Checked if v=="1" else QtCore.Qt.CheckState.Unchecked)
                else:
                    x.setText(v)
                    if j==0:x.setFlags(x.flags()&~QtCore.Qt.ItemFlag.ItemIsEditable)
    def paste(self,text):
        if not self.isEnabled():raise ValueError("Disconnect before editing setup")
        data=list(csv.reader(io.StringIO(text),dialect=csv.excel_tab))
        if not data:return
        if [v.strip().lower() for v in data[0]] in (HEADER,HEADER[:6]):self.put(parse(data));return
        rows=self.rows();i,j=self.currentRow(),self.currentColumn()
        if i<0 or j<0:raise ValueError("Select destination cell")
        for a,r in enumerate(data):
            if i+a>=160 or j+len(r)>8:raise ValueError("Paste outside table")
            rows[i+a][j:j+len(r)]=r
        self.put(validate(rows))
    def keyPressEvent(self,e):
        if e.matches(QtGui.QKeySequence.StandardKey.Copy):
            ranges=self.selectedRanges()
            if ranges:
                a=ranges[0];s=io.StringIO();w=csv.writer(s,dialect=csv.excel_tab)
                for i in range(a.topRow(),a.bottomRow()+1):w.writerow([self.value(i,j) for j in range(a.leftColumn(),a.rightColumn()+1)])
                QtWidgets.QApplication.clipboard().setText(s.getvalue())
            return
        if e.matches(QtGui.QKeySequence.StandardKey.Paste):
            try:self.paste(QtWidgets.QApplication.clipboard().text())
            except ValueError as exc:self.error.emit(str(exc))
            return
        super().keyPressEvent(e)
def print_setup(rows,parent=None,pdf=None):
    doc=QtGui.QTextDocument()
    content="<h2>Vibration DAS — Channel setup</h2><p>Engineering = voltage × calibration factor / sensitivity (V/unit) + offset</p><table border='1' cellspacing='0' cellpadding='3'><tr>"+"".join("<th>"+html.escape(x)+"</th>" for x in HEADER)+"</tr>"
    for r in validate(rows):content+="<tr>"+"".join("<td>"+html.escape(v)+"</td>" for v in r)+"</tr>"
    doc.setHtml(content+"</table>")
    p=QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.PrinterMode.HighResolution);p.setPageOrientation(QtGui.QPageLayout.Orientation.Landscape)
    if pdf:p.setOutputFormat(QtPrintSupport.QPrinter.OutputFormat.PdfFormat);p.setOutputFileName(str(pdf))
    elif QtPrintSupport.QPrintDialog(p,parent).exec()!=QtWidgets.QDialog.DialogCode.Accepted:return False
    doc.print_(p);return True
