"""Compiled DLL export inventory and controlled negative inputs; package tamper test."""
from python_dll_test import C,np,U32,U64,SZ,D,P,FP,DP,LIB,ROOT,bind,unittest
import pathlib,re,sys,tempfile,subprocess,zipfile,json
sys.path.insert(0,str(ROOT/"scripts"))
class TestQualification(unittest.TestCase):
    def test_all_header_exports_present(self):
        declared=set()
        for p in (ROOT/"include").glob("*.h"):
            declared.update(re.findall(r"\b(ve_[a-z0-9_]+)\s*\(",p.read_text()))
        self.assertGreaterEqual(len(declared),60)
        for name in sorted(declared):self.assertTrue(getattr(LIB,name),name)
        self.assertEqual(bind("ve_abi_version",U32,[])(),1)
        print(f"Export inventory: {len(declared)} declared functions present")
    def test_null_handles_and_invalid_sizes(self):
        for name in ("ve_destroy","ve_multi_destroy","ve_sine_destroy","ve_shock_destroy","ve_filter_destroy","ve_math_calculus_destroy","ve_waterfall_destroy","ve_ns_close","ve_sim_destroy"):
            bind(name,None,[P])(None)
        f=bind("ve_submit",C.c_int32,[P,U64,U32,FP,SZ])
        self.assertEqual(f(None,0,1,None,1),-1)
        f=bind("ve_ns_decode_array",C.c_int32,[U32,C.POINTER(C.c_uint8),SZ,FP,SZ])
        x=(C.c_uint8*4)(4,0,0,0);y=np.full(2,7,dtype=np.float32)
        self.assertEqual(f(0,x,4,y.ctypes.data_as(FP),2),-1)
        np.testing.assert_array_equal(y,7)
        self.assertEqual(f(0,x,4,y.ctypes.data_as(FP),2**63),-1)
    def test_extracted_sdk_and_tamper(self):
        from package_windows import verify
        archive=ROOT/"dist/vibration-engine-windows-x64.zip"
        with tempfile.TemporaryDirectory() as d:
            dst=pathlib.Path(d)
            with zipfile.ZipFile(archive) as z:
                for name in z.namelist():
                    p=pathlib.PurePosixPath(name)
                    self.assertFalse(p.is_absolute() or ".." in p.parts or ":" in name or "\\" in name)
                z.extractall(dst)
            verify(dst)
            m=json.loads((dst/"manifest.json").read_text())
            self.assertEqual(m["version"],"0.2.0-rc.1")
            self.assertEqual(m["target"],"windows-x64")
            self.assertIn("Cargo.lock",m["files"])
            subprocess.run([sys.executable,"-B",str(dst/"python/live_demo.py"),"--headless","--channels","8","--blocks","2"],check=True,timeout=30)
            p=dst/"README.md";p.write_bytes(p.read_bytes()+b"tamper")
            with self.assertRaises(RuntimeError):verify(dst)
if __name__=="__main__":unittest.main(verbosity=2)
