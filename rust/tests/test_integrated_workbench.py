import os,sys,pathlib,unittest
os.environ.setdefault("QT_QPA_PLATFORM","windows")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
from PySide6 import QtWidgets,QtTest
from dashboard import Dashboard
from offline_review import OfflineReview
from display_workbench import PlotReview,Waterfall
class Integrated(unittest.TestCase):
    def test_workbench_construction(self):
        app=QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        w=Dashboard();w.show()
        try:
            for cls in (PlotReview,Waterfall,OfflineReview):
                v=cls(w);v.show();QtTest.QTest.qWait(100)
                if isinstance(v,OfflineReview):self.assertEqual(v.analysis_tabs.count(),4)
                v.close()
        finally:w.close()
if __name__=="__main__":unittest.main(verbosity=2)
