"""Short paced smoke, not a 600-second or 24-hour qualification."""
import sys,pathlib,unittest,json
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
from endurance import run,Histogram
class TestEndurance(unittest.TestCase):
    def test_paced_compiled_dll(self):
        results=[]
        for c in (128,160):
            r=run(channels=c,seconds=2.,profile="selected")
            results.append(r)
            self.assertTrue(r["passed"],r)
            self.assertEqual(r["processed_blocks"],40)
            self.assertEqual(r["generated_bytes"],c*102400*4*2)
            self.assertEqual(r["full_rejections"],0)
            self.assertEqual(r["24_hour"],"NOT RUN")
        pathlib.Path("endurance-smoke.json").write_text(json.dumps(results,indent=2))
        print(json.dumps(results,indent=2))
    def test_histogram_bounded(self):
        h=Histogram()
        for x in (.001,.002,.004,.1):h.add(x)
        r=h.report();self.assertEqual(r["count"],4);self.assertEqual(r["max_ms"],100.)
        self.assertLessEqual(r["p99_upper_ms"],100.)
if __name__=="__main__":unittest.main(verbosity=2)
