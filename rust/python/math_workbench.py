"""Non-destructive offline signal operations and explicitly launched user routines."""
import pathlib,tempfile,subprocess,sys
import numpy as np
from scipy.signal import butter,bessel,sosfilt,medfilt
from scipy.integrate import cumulative_trapezoid
def operate(a,fs,op,b=None,value=1.,width=5,degree=2,lo=100.,hi=1000.,order=4,family="Butterworth",start=0,count=0):
    a=np.asarray(a);b=None if b is None else np.asarray(b)
    if a.ndim!=1 or not len(a) or not np.isfinite(a).all() or fs<=0:raise ValueError("Invalid signal")
    if op in ("Add","Subtract","Multiply","Divide","Power"):
        q=value if b is None else b
        if b is not None and b.shape!=a.shape:raise ValueError("Operands must share sample grid")
        with np.errstate(all="ignore"):y={"Add":np.add,"Subtract":np.subtract,"Multiply":np.multiply,"Divide":np.divide,"Power":np.power}[op](a,q)
    elif op=="Integrate":y=cumulative_trapezoid(a,dx=1/fs,initial=0)
    elif op=="Differentiate":y=np.r_[0,np.diff(a)*fs]
    elif op in ("Sin","Cos","Tan","Asin","Acos","Atan","Sinh","Cosh","Tanh","Asinh","Acosh","Atanh","Abs","Sqrt","Log","Exp"):
        fn={"Sin":np.sin,"Cos":np.cos,"Tan":np.tan,"Asin":np.arcsin,"Acos":np.arccos,"Atan":np.arctan,"Sinh":np.sinh,"Cosh":np.cosh,"Tanh":np.tanh,"Asinh":np.arcsinh,"Acosh":np.arccosh,"Atanh":np.arctanh,"Abs":np.abs,"Sqrt":np.sqrt,"Log":np.log,"Exp":np.exp}[op]
        with np.errstate(all="ignore"):y=fn(a)
    elif op=="Smooth":
        if not 1<=width<=len(a):raise ValueError("Invalid width")
        left=width//2;right=width-1-left;y=np.convolve(np.pad(a,(left,right),mode="edge"),np.ones(width)/width,mode="valid")
    elif op in ("Polynomial fit","Remove polynomial trend"):
        if not 0<=degree<=8 or degree>=len(a):raise ValueError("Invalid degree")
        x=np.linspace(-1,1,len(a));p=np.polynomial.polynomial.polyval(x,np.polynomial.polynomial.polyfit(x,a,degree));y=p if op=="Polynomial fit" else a-p
    elif op=="Remove spikes":
        if np.iscomplexobj(a) or width%2!=1 or not 3<=width<=len(a) or value<0:raise ValueError("Real signal, odd width, nonnegative threshold required")
        med=medfilt(a,width);y=np.where(np.abs(a-med)>value,med,a)
    elif op in ("Low-pass","High-pass","Band-pass","Band-stop"):
        f=butter if family=="Butterworth" else bessel;kind={"Low-pass":"lowpass","High-pass":"highpass","Band-pass":"bandpass","Band-stop":"bandstop"}[op]
        cutoff=[lo,hi] if op.startswith("Band") else lo
        if not 0<lo<fs/2 or (op.startswith("Band") and not lo<hi<fs/2):raise ValueError("Math cutoff must be positive, ordered and below Nyquist")
        kw={} if family=="Butterworth" else {"norm":"mag"}
        y=sosfilt(f(order,cutoff,btype=kind,fs=fs,output="sos",**kw),a)
    elif op=="Copy":y=a.copy()
    elif op=="Append":
        if b is None:raise ValueError("Second signal required")
        y=np.concatenate([a,b])
    elif op in ("Extract","Replace","Repair"):
        if not 0<=start<len(a) or not 1<=count<=len(a)-start:raise ValueError("Invalid sample range")
        if op=="Extract":y=a[start:start+count].copy()
        elif op=="Replace":
            if b is None or len(b)<count:raise ValueError("Replacement signal too short")
            y=a.copy();y[start:start+count]=b[:count]
        else:
            if start==0 or start+count==len(a):raise ValueError("Repair requires valid samples on both sides")
            y=a.copy();y[start:start+count]=np.linspace(a[start-1],a[start+count],count+2)[1:-1]
    else:raise ValueError("Unknown operation")
    if not len(y) or not np.isfinite(y).all():raise ValueError("Operation produced nonfinite or empty data")
    return y
def user_routine(executable,args,x,fs,timeout=60):
    """Trusted local executable contract: input/output NPZ paths appended to argv.
    No shell. External tools need their own adapter supporting NPZ.
    """
    if not pathlib.Path(executable).is_file():raise ValueError("Select a trusted executable")
    with tempfile.TemporaryDirectory() as t:
        p=pathlib.Path(t);source=p/"input.npz";out=p/"output.npz";np.savez(source,signal=x,fs=fs)
        result=subprocess.run([executable,*args,str(source),str(out)],shell=False,timeout=timeout,capture_output=True,text=True)
        if result.returncode:raise RuntimeError(result.stderr[-2000:])
        if not out.is_file() or out.stat().st_size>64*1024**2:raise ValueError("Invalid routine output")
        with np.load(out,allow_pickle=False) as f:y=np.array(f["signal"])
        if y.ndim!=1 or not 1<=len(y)<=2_000_000 or not np.isfinite(y).all():raise ValueError("Invalid routine result")
        return y
