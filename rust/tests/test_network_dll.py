from python_dll_test import C,np,U32,U64,SZ,P,FP,bind,unittest
import base64,pathlib,struct,socket,threading,queue
B=C.POINTER(C.c_uint8)
decode=bind("ve_ns_decode_array",C.c_int32,[U32,B,SZ,FP,SZ])
open_ns=bind("ve_ns_open",P,[U32,C.c_uint16,B,SZ,B,SZ,U64,U32,SZ,U32,U32])
read=bind("ve_ns_read",C.c_int32,[P,FP,SZ]);close=bind("ve_ns_close",None,[P])
H=struct.Struct(">2sIHBBHH")
def frame(t,p=b""):return H.pack(b"C7",len(p),0,t,1,1001,1001)+p
def exact(s,n):
    b=b""
    while len(b)<n:
        q=s.recv(n-len(b))
        if not q:raise EOFError()
        b+=q
    return b
def recv(s):
    m,n,fl,t,v,a,b=H.unpack(exact(s,14));assert m==b"C7" and v==1
    return t,exact(s,n)
def buf(b):return (C.c_uint8*len(b)).from_buffer_copy(b)
def flat(x):
    b=np.asarray(x,dtype="<f4").tobytes();return struct.pack("<I",len(b)+4)+b
class TestNetwork(unittest.TestCase):
    def test_capture(self):
        raw=base64.b64decode((pathlib.Path(__file__).parent/"fixtures/type_dbl_array.b64").read_text())
        pos=0;tested=0
        while pos<len(raw):
            m,n,fl,t,v,a,b=H.unpack_from(raw,pos);self.assertEqual(m,b"C7")
            p=raw[pos+14:pos+14+n];pos+=14+n
            if t!=6 or struct.unpack_from('<II',p,0)!=(0x01000002,0x00f00001):continue
            cnt=struct.unpack_from("<I",p,8)[0];off=12
            for _ in range(cnt):
                size=struct.unpack_from("<I",p,off)[0];element=p[off:off+size];off+=size
                x=np.frombuffer(element[4:],dtype="<f8");y=np.empty(x.size,dtype=np.float32)
                self.assertEqual(decode(1,buf(element),len(element),y.ctypes.data_as(FP),y.size),0)
                np.testing.assert_array_equal(y,x.astype(np.float32));tested+=1
            self.assertEqual(off,len(p))
        self.assertGreater(tested,0)
    def test_loopback(self):
        errors=queue.Queue();listener=socket.socket();listener.bind(("127.0.0.1",0));listener.listen()
        listener.settimeout(10);port=listener.getsockname()[1];x=np.arange(8,dtype=np.float32)
        def peer():
            try:
                s,_=listener.accept()
                with s:
                    s.settimeout(10)
                    assert recv(s)[0]==0xe0;s.sendall(frame(0xe1))
                    assert recv(s)[0]==0xdf;assert recv(s)[0]==0xe3
                    s.sendall(frame(0xdf,b"12345678")+frame(0xe4,b"\0"*4))
                    t,p=recv(s);assert t==1
                    ident=p[:8];local=struct.unpack_from("<I",p,8)[0];remote=0x700001
                    s.sendall(frame(2,b"12345678"+ident+struct.pack("<IIII",remote,local,2,2)+b"\1"))
                    assert recv(s)[0]==3;assert recv(s)[0]==5
                    data=frame(6,struct.pack("<III",remote,local,2)+flat(x)+flat(x+10))
                    for i in range(0,len(data),7):s.sendall(data[i:i+7])
                    for typ,count in [(7,2),(8,1),(8,1)]:
                        t,p=recv(s);assert t==typ and struct.unpack("<III",p)==(local,remote,count)
                    s.sendall(frame(6,struct.pack("<III",remote,local,1)+b"bad"))
            except BaseException as e:errors.put(e)
            finally:listener.close()
        thread=threading.Thread(target=peer,daemon=True);thread.start()
        w=b"ni.dex://localhost/data/writer";r=b"ni.dex://localhost/data/reader"
        h=open_ns(0x7f000001,port,buf(w),len(w),buf(r),len(r),123,0,8,2,5000)
        self.assertTrue(h)
        try:
            y=np.empty(8,dtype=np.float32)
            for expected in (x,x+10):
                self.assertEqual(read(h,y.ctypes.data_as(FP),8),0);np.testing.assert_array_equal(y,expected)
            self.assertEqual(read(h,y.ctypes.data_as(FP),8),-6)
            self.assertEqual(read(h,y.ctypes.data_as(FP),8),-3)
        finally:close(h);thread.join(12)
        self.assertFalse(thread.is_alive())
        if not errors.empty():raise errors.get()
    def test_bad_array(self):
        a=flat([1,2]);y=np.empty(2,dtype=np.float32)
        self.assertEqual(decode(0,buf(a[:-1]),len(a)-1,y.ctypes.data_as(FP),2),-1)
        a=flat([1,np.nan]);self.assertEqual(decode(0,buf(a),len(a),y.ctypes.data_as(FP),2),-1)
if __name__=="__main__":unittest.main(verbosity=2)
