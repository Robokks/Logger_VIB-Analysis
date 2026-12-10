import pathlib,sys,tempfile,unittest,os
os.environ.setdefault("QT_QPA_PLATFORM","windows")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtWidgets
import pyqtgraph as pg
from display_workbench import peaks,report,word_report,PlotReview
from unittest.mock import patch
from zipfile import ZipFile
from io import BytesIO
from lxml import etree
from openpyxl import load_workbook
from docx import Document
class DisplayTest(unittest.TestCase):
    def test_peaks(self):
        self.assertEqual(peaks(np.arange(7),[0,2,0,5,0,3,0],1,5,3,6),[(3.,5.),(5.,3.)])
    def test_native_word_chart_and_cursor_snapshots(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        owner=QtWidgets.QWidget();owner.dark=False
        p=PlotReview(owner,include_live=False);x=np.arange(10.,dtype=float)
        key=p.add_plot("Numeric spectrum",[("CH001",x,x*x),("CH002",x*2,x+1)])
        p.add_point(key,"CH001",2.,4.);p.track_at(key,3.,9.)
        p.plots[key].setLabel("bottom","Frequency",units="Hz")
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp)/"native.docx"
            with patch.object(QtWidgets.QFileDialog,"getSaveFileName",return_value=(str(out),"Word")):p.word(False)
            with ZipFile(out) as z:
                ns={"c":"http://schemas.openxmlformats.org/drawingml/2006/chart","r":"http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
                names=z.namelist();self.assertFalse(any(n.startswith("word/media/") for n in names))
                charts=[n for n in names if n.startswith("word/charts/chart") and n.endswith(".xml")];self.assertEqual(len(charts),1)
                tree=etree.fromstring(z.read(charts[0]));self.assertEqual(len(tree.xpath("//c:scatterChart/c:ser",namespaces=ns)),3)
                self.assertEqual(tree.xpath("//c:scatterChart/c:ser[3]/c:marker/c:symbol/@val",namespaces=ns),["circle"])
                self.assertEqual(tree.xpath("//c:scatterChart/c:ser[3]/c:xVal//c:pt/c:v/text()",namespaces=ns),["2.0","3.0"])
                self.assertEqual(tree.xpath("//c:scatterChart/c:ser[3]/c:yVal//c:pt/c:v/text()",namespaces=ns),["4.0","9.0"])
                self.assertTrue(tree.xpath("//c:externalData/@r:id",namespaces=ns));self.assertIn("Data!$A$2:$A$11",tree.xpath("//c:f/text()",namespaces=ns))
                book=[n for n in names if n.startswith("word/embeddings/") and n.endswith(".xlsx")];self.assertEqual(len(book),1)
                wb=load_workbook(BytesIO(z.read(book[0])),read_only=True)
                try:
                    self.assertEqual(list(wb["Data"].values)[3][:4],(2,4,4,3))
                    self.assertEqual(list(wb["Cursor points"].values)[1:], [("CH001",2,4),("Tracking: CH001",3,9)])
                finally:wb.close()
            doc=Document(out);self.assertIn("Tracking: CH001",[row.cells[0].text for row in doc.tables[0].rows]);self.assertTrue(any("Word cannot provide" in v.text for v in doc.paragraphs))
            wk=p.add_waterfall("Waterfall",np.array([0.,1.]),x,np.stack([x,x+1]));p.track_at(wk,3,1)
            out2=pathlib.Path(tmp)/"all.docx"
            with patch.object(QtWidgets.QFileDialog,"getSaveFileName",return_value=(str(out2),"Word")):p.word(True)
            with ZipFile(out2) as z:
                self.assertEqual(len([n for n in z.namelist() if n.startswith("word/charts/chart") and n.endswith(".xml")]),2)
                self.assertFalse(any(n.startswith("word/media/") for n in z.namelist()))
            self.assertTrue(any("cannot reproduce the interactive waterfall" in a.text for a in Document(out2).paragraphs))
        p.close();owner.close()
    def test_chart_envelope_preserves_extrema(self):
        from word_chart import envelope
        x=np.arange(100000.);y=np.zeros_like(x);y[43210]=100;y[43211]=-50
        a,b=envelope(x,y,2000);self.assertLessEqual(len(a),2000);self.assertEqual(a[0],0);self.assertEqual(a[-1],99999);self.assertEqual(b.max(),100);self.assertEqual(b.min(),-50)
    def test_pdf_word(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        p=pg.PlotWidget();x=np.arange(10.);p.plot(x,x*x);p.resize(800,400);p.show();app.processEvents()
        with tempfile.TemporaryDirectory() as tmp:
            a=pathlib.Path(tmp)/"plots.pdf";b=a.with_suffix(".docx")
            self.assertTrue(report([("Test",p)],{"Test":[("CH001",2,4)]},a));self.assertGreater(a.stat().st_size,1000)
            word_report([("Test",p)],{"Test":[("CH001",x,x*x)]},{"Test":[("CH001",2,4)]},b);self.assertGreater(b.stat().st_size,1000);self.assertTrue((a.parent/"plots_plot_1.csv").is_file());self.assertTrue((a.parent/"plots_cursor.html").is_file())
        p.close()
if __name__=="__main__":unittest.main(verbosity=2)
