import pathlib,sys,tempfile,unittest,os
os.environ.setdefault("QT_QPA_PLATFORM","windows")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
import numpy as np
from PySide6 import QtWidgets
import pyqtgraph as pg
from display_workbench import peaks,report,word_report
class DisplayTest(unittest.TestCase):
    def test_peaks(self):
        self.assertEqual(peaks(np.arange(7),[0,2,0,5,0,3,0],1,5,3,6),[(3.,5.),(5.,3.)])
    def test_pdf_word(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        p=pg.PlotWidget();x=np.arange(10.);p.plot(x,x*x);p.resize(800,400);p.show();app.processEvents()
        with tempfile.TemporaryDirectory() as tmp:
            a=pathlib.Path(tmp)/"plots.pdf";b=a.with_suffix(".docx")
            self.assertTrue(report([("Test",p)],{"Test":[("CH001",2,4)]},a));self.assertGreater(a.stat().st_size,1000)
            word_report([("Test",p)],{"Test":[("CH001",x,x*x)]},{"Test":[("CH001",2,4)]},b);self.assertGreater(b.stat().st_size,1000);self.assertTrue((a.parent/"plots_plot_1.csv").is_file());self.assertTrue((a.parent/"plots_cursor.html").is_file())
        p.close()
if __name__=="__main__":unittest.main(verbosity=2)
