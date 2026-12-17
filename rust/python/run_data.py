"""Recorded run read-only access and interchange for bounded selected data ranges."""
import json,pathlib,csv,tempfile,os
import numpy as np
from scipy.io import savemat
from acquisition_part1 import load
class Run:
    def __init__(self,path):
        self._tdms_reader=None;self._tdms_channels={};self.recovery=None;self.data=None;self.closed=False
        try:self._open(path)
        except BaseException:
            self.close()
            raise
    def __enter__(self):
        if self.closed:raise ValueError("Recording is closed")
        return self
    def __exit__(self,*exc):self.close()
    def _open(self,path):
        self.path=pathlib.Path(path).resolve()
        if self.path.suffix.lower()==".tdms":self.path=self.path.parent
        self.meta=json.loads((self.path/"event.json").read_text(encoding="utf-8"))
        if self.meta.get("format") not in ("VIB-raw-1","VIB-tdms-1"):raise ValueError("Unsupported recording")
        self.tdms=self.meta["format"]=="VIB-tdms-1"
        self.fs=float(self.meta["sample_rate_hz"]);self.ids=self.meta["channel_ids"];self.rows={r[0]:r for r in load(self.path/"channels.csv")}
        if not 1<=len(self.ids)<=160 or len(set(self.ids))!=len(self.ids) or any(i not in self.rows for i in self.ids) or not np.isfinite(self.fs) or self.fs<=0:raise ValueError("Invalid capture metadata")
        # The data file may carry the user's recording name; it must stay a plain file inside this folder.
        data=self.meta.get("data") or ("waveform.tdms" if self.tdms else "voltage.f32")
        if not isinstance(data,str) or pathlib.Path(data).name!=data or pathlib.Path(data).suffix.lower()!=(".tdms" if self.tdms else ".f32"):raise ValueError("Invalid recording data file name")
        if self.tdms:
            from nptdms import TdmsFile
            p=self.path/data;self.state=self.meta["state"];self.checkpoint_count=int(self.meta["samples_per_channel"]);self.trailing=max(0,p.stat().st_size-int(self.meta["committed_bytes"]));self.uncheckpointed=0
            committed=int(self.meta["committed_bytes"]);self.recovery=None;self.tdms_path=p
            if committed<=0 or committed>p.stat().st_size:raise ValueError("TDMS durable checkpoint outside file")
            if self.trailing:
                if self.state=="COMPLETE":raise ValueError("Unexpected trailing TDMS bytes")
                # Never modify the original: discard uncommitted tail in a bounded-copy recovery file.
                import tempfile
                self.recovery=tempfile.TemporaryDirectory(prefix="vib-tdms-recovery-");self.tdms_path=pathlib.Path(self.recovery.name)/"committed.tdms"
                with p.open("rb") as src,self.tdms_path.open("wb") as dst:
                    remaining=committed
                    while remaining:
                        chunk=src.read(min(1024*1024,remaining))
                        if not chunk:raise OSError("TDMS truncated before committed checkpoint")
                        dst.write(chunk);remaining-=len(chunk)
            self._tdms_reader=TdmsFile.open(self.tdms_path)
            self._tdms_channels={ch:self._tdms_reader["Waveforms"][ch] for ch in self.ids}
            lengths=[len(c) for c in self._tdms_channels.values()]
            if any(n<self.checkpoint_count for n in lengths):raise ValueError("TDMS data shorter than durable checkpoint")
            self.count=self.checkpoint_count;self.data=None
            if self.count<1:raise ValueError("No committed TDMS samples")
            if self.state=="COMPLETE" and (any(n!=self.count for n in lengths) or self.count!=self.checkpoint_count or self.trailing):raise ValueError("Complete TDMS size mismatch")
            return
        p=self.path/data;size=p.stat().st_size;stride=4*len(self.ids)
        self.count=size//stride;self.trailing=size%stride
        self.state=self.meta["state"];self.checkpoint_count=int(self.meta["samples_per_channel"]);self.uncheckpointed=max(0,self.count-self.checkpoint_count)
        if self.state=="COMPLETE" and (self.trailing or self.count!=self.meta["samples_per_channel"]):raise ValueError("Complete recording size mismatch")
        if self.count<1:raise ValueError("No complete sample rows")
        self.data=np.memmap(p,dtype="<f4",mode="r",shape=(self.count,len(self.ids)))
    def close(self):
        self.closed=True
        reader=getattr(self,"_tdms_reader",None)
        if reader is not None:reader.close();self._tdms_reader=None;self._tdms_channels={}
        recovery=getattr(self,"recovery",None)
        if recovery is not None:recovery.cleanup();self.recovery=None
        data=getattr(self,"data",None)
        if data is not None:
            data._mmap.close();self.data=None
    def __del__(self):
        try:self.close()
        except Exception:pass
    def selection(self,start_seconds,seconds,channels=1,max_values=8_000_000,entire=False):
        start=0 if entire else round(start_seconds*self.fs);count=self.count if entire else round(seconds*self.fs)
        if start<0 or count<1 or start+count>self.count:raise ValueError(f"Requested {seconds:g} s from {start_seconds:g} s exceeds available recorded duration {self.count/self.fs:g} s")
        if count*channels>max_values:raise ValueError(f"Selection {count:,} samples/channel × {channels} exceeds {max_values:,} sample-value memory limit. Shorten interval or use streaming recorded batch report.")
        return start,count
    def extract_range(self,channel,start,count,engineering=True):
        if count<1 or start<0 or start+count>self.count:raise ValueError("Requested sample range exceeds recording")
        if count>8_000_000:raise ValueError("Selection exceeds 8 million samples; use streaming recorded batch report")
        y=np.empty(count,dtype=np.float64)
        for i in range(0,count,2_000_000):
            n=min(2_000_000,count-i);_,q=self.extract(channel,start+i,n,engineering);y[i:i+n]=q
        return np.arange(start,start+count)/self.fs,y
    def extract(self,channel,start=0,count=102400,engineering=True):
        if self.closed:raise ValueError("Recording is closed")
        if channel not in self.ids or start<0 or count<1 or count>2_000_000 or start>=self.count:raise ValueError("Invalid channel or range (max 2M samples per selection)")
        if self.tdms:
            if not engineering:raise ValueError("TDMS contains engineering units only")
            if self._tdms_reader is None:raise ValueError("Recording is closed")
            y=np.asarray(self._tdms_channels[channel][start:min(self.count,start+count)],dtype=np.float64)
            return np.arange(start,start+len(y))/self.fs,y
        y=np.array(self.data[start:min(self.count,start+count),self.ids.index(channel)],dtype=np.float64)
        r=self.rows[channel]
        if engineering:y=y*float(r[4])/float(r[7])+float(r[5])
        return np.arange(start,start+len(y))/self.fs,y
def export_series(path,series,kind="time",binary_uff=False):
    """Series tuples (name,x,y,unit). Preserve complex ordinates."""
    p=pathlib.Path(path);ext=p.suffix.lower()
    if not series:raise ValueError("No data selected")
    if ext in (".uff",".unv",".58",".58b"):
        import pyuff
        sets=[]
        for i,(name,x,y,unit) in enumerate(series):
            x=np.asarray(x,dtype=float);y=np.asarray(y,dtype=np.complex128 if np.iscomplexobj(y) else np.float64)
            if x.ndim!=1 or y.shape!=x.shape or not len(x):raise ValueError("Invalid UFF series")
            even=len(x)>1 and np.allclose(np.diff(x),x[1]-x[0],rtol=1e-7,atol=1e-12)
            sets.append(pyuff.prepare_58(binary=int(binary_uff or ext==".58b"),id1=name[:80],func_type=1 if kind=="time" else 0,rsp_node=i+1,rsp_dir=0,ref_node=0,ref_dir=0,abscissa_spec_data_type=17 if kind=="time" else 0,ordinate_spec_data_type=0,orddenom_spec_data_type=0,z_axis_spec_data_type=0,ord_data_type=6 if np.iscomplexobj(y) else 4,abscissa_spacing=int(even),abscissa_min=float(x[0]),abscissa_inc=float(x[1]-x[0]) if even else 0.,abscissa_axis_units_lab="s" if kind=="time" else "Hz",ordinate_axis_units_lab=unit[:20],x=x,data=y))
        # pyUFF 2.5.8's binary overwrite path reopens with wb/wt,
        # truncating the dataset header and payload. Append to a new empty
        # temporary file, verify the result, then atomically replace destination.
        fd,tmp=tempfile.mkstemp(prefix=p.name+".",suffix=".uff",dir=p.parent)
        os.close(fd)
        try:
            pyuff.UFF(tmp).write_sets(sets,mode="add")
            check_sets=import_uff(tmp)
            if len(check_sets)!=len(sets):raise ValueError("UFF dataset count mismatch")
            for (_,xx,yy,_),(_,sx,sy,_) in zip(check_sets,series):
                if xx.shape!=np.shape(sx) or yy.shape!=np.shape(sy) or not np.allclose(xx,sx,rtol=1e-5,atol=1e-8) or not np.allclose(yy,sy,rtol=1e-5,atol=1e-8,equal_nan=True):raise ValueError("UFF export roundtrip mismatch")
            os.replace(tmp,p)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    elif ext==".mat":
        savemat(str(p),{f"x{i+1}":x for i,(_,x,_,_) in enumerate(series)}|{f"y{i+1}":y for i,(_,_,y,_) in enumerate(series)}|{"names":np.array([s[0] for s in series],dtype=object),"units":np.array([s[3] for s in series],dtype=object)})
    elif ext==".npz":
        np.savez(p,**{f"x{i+1}":x for i,(_,x,_,_) in enumerate(series)},**{f"y{i+1}":y for i,(_,_,y,_) in enumerate(series)},names=np.array([s[0] for s in series]),units=np.array([s[3] for s in series]))
    elif ext in (".csv",".txt",".asc",".tsv"):
        with p.open("w",newline="",encoding="utf-8") as f:
            w=csv.writer(f,dialect=csv.excel if ext==".csv" else csv.excel_tab);w.writerow(["name","x","real","imag","unit"])
            for name,x,y,unit in series:w.writerows((name,a,b.real,b.imag,unit) for a,b in zip(x,y))
    else:raise ValueError("Choose UFF, CSV, ASCII, MAT or NPZ")
def import_uff(path):
    import pyuff
    if pathlib.Path(path).stat().st_size>256*1024**2:raise ValueError("UFF file exceeds 256 MiB import limit")
    u=pyuff.UFF(str(path));sets=u.read_sets();sets=[sets] if isinstance(sets,dict) else sets
    return [(str(d.get("id1","UFF channel")),np.asarray(d["x"]),np.asarray(d["data"]),str(d.get("ordinate_axis_units_lab",""))) for d in sets if d.get("type")==58]
def isolate_rows(rows,ids):
    from acquisition_part1 import validate
    rows=validate(rows);ids=set(ids)
    if not ids or not ids.issubset({r[0] for r in rows}):raise ValueError("Invalid channel isolation selection")
    for row in rows:
        if row[0] in ids:row[6]="0"
    return rows
def diagnose(data,limit,flat_threshold):
    x=np.asarray(data,dtype=np.float64)
    if x.ndim!=2 or x.shape[1]<2 or not 0<limit or flat_threshold<0:raise ValueError("Invalid diagnostic settings")
    result=[]
    for row in x:
        if not np.isfinite(row).all():result.append(("NONFINITE",float("nan"),float("nan")));continue
        rms=float(np.sqrt(np.mean(row*row)));span=float(np.ptp(row))
        status="CLIPPING SUSPECT" if np.max(np.abs(row))>=limit else "FLATLINE SUSPECT" if span<=flat_threshold else "SIGNAL PRESENT"
        result.append((status,rms,span))
    return result
def calibrate_row(row,voltage,expected,tolerance):
    r=list(row);voltage=float(voltage);expected=float(expected);tolerance=float(tolerance)
    if not all(np.isfinite([voltage,expected,tolerance])) or tolerance<0:raise ValueError("Invalid reference")
    observed=voltage*float(r[4])/float(r[7])+float(r[5])
    passed=abs(observed-expected)<=tolerance
    if not passed:r[6]="0"
    return r,observed,passed
