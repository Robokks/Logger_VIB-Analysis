"""Part 1 setup and streaming triggered voltage recorder."""
import csv,json,math,pathlib,uuid,datetime,os,shutil,time
import numpy as np
HEADER=["channel","name","direction","unit","gain","offset","enabled","sensitivity_v_per_unit"]
def defaults():
    return [[f"CH{i+1:03d}",f"CH{i+1:03d}","+X","g","1","0","1","1"] for i in range(160)]
def validate(rows):
    if len(rows)!=160:raise ValueError("Expected 160 setup rows")
    out=[]
    for i,row in enumerate(rows):
        if len(row)!=8:raise ValueError(f"Invalid row {i+1}: expected 8 fields")
        r=[str(x).strip() if x is not None else "" for x in row];r[2]=r[2].upper()
        r[6]={"true":"1","yes":"1","false":"0","no":"0"}.get(r[6].lower(),r[6])
        if r[0]!=f"CH{i+1:03d}" or not r[1] or not r[3] or r[2] not in ("+X","-X","+Y","-Y","+Z","-Z") or r[6] not in ("0","1"):raise ValueError(f"Invalid channel setup row {i+1}")
        g,o,s=map(float,(r[4],r[5],r[7]))
        if not all(math.isfinite(v) and abs(v)<=1e20 for v in (g,o,s)) or s<=0 or abs(g/s)>1e20:raise ValueError(f"Invalid calibration/sensitivity row {i+1}")
        out.append(r)
    return out
def parse(rows):
    rows=[list(r) for r in rows if any(x is not None and str(x).strip() for x in r)]
    if not rows:raise ValueError("Empty setup")
    h=[str(x).strip().lower() for x in rows[0]]
    if h==HEADER[:6]:return validate([r[:6]+["1","1"] for r in rows[1:]])
    if h!=HEADER:raise ValueError("Incorrect setup header")
    return validate(rows[1:])
def load(path):
    p=pathlib.Path(path)
    if p.stat().st_size>8*1024*1024:raise ValueError("Setup too large")
    if p.suffix.lower()==".xlsx":
        from openpyxl import load_workbook
        wb=load_workbook(p,read_only=True,data_only=True)
        try:
            rows=list(wb.active.iter_rows(max_row=162,max_col=8,values_only=True))
            if rows and list(rows[0][:6])==HEADER[:6] and all(v is None for v in rows[0][6:]):rows=[r[:6] for r in rows]
            return parse(rows)
        finally:wb.close()
    with p.open(newline="",encoding="utf-8-sig") as f:
        first=f.readline();f.seek(0);return parse(csv.reader(f,dialect=csv.excel_tab if "\t" in first else csv.excel))
def save(path,rows):
    rows=validate(rows);p=pathlib.Path(path)
    if p.suffix.lower()==".xlsx":
        from openpyxl import Workbook
        wb=Workbook();ws=wb.active;ws.title="Channels";ws.append(HEADER)
        for r in rows:ws.append(r)
        ws.freeze_panes="C2";wb.save(p);return
    with p.open("w",encoding="utf-8",newline="") as f:
        w=csv.writer(f,dialect=csv.excel_tab if p.suffix.lower() in (".txt",".tsv") else csv.excel);w.writerow(HEADER);w.writerows(rows)
class Trigger:
    def __init__(self,mode,threshold):
        if mode not in ("Manual","Positive","Negative","Transient") or not math.isfinite(threshold) or (mode=="Transient" and threshold<=0):raise ValueError("Invalid trigger configuration")
        self.mode=mode;self.threshold=threshold;self.prev=None
    def find(self,x,manual=False):
        if self.mode=="Manual":return 0 if manual else None
        x=np.asarray(x)
        if self.mode=="Transient":x=np.abs(x)
        prev=np.empty_like(x);prev[0]=x[0] if self.prev is None else self.prev;prev[1:]=x[:-1];self.prev=float(x[-1])
        hits=np.flatnonzero((prev>self.threshold)&(x<=self.threshold) if self.mode=="Negative" else (prev<self.threshold)&(x>=self.threshold))
        return int(hits[0]) if len(hits) else None
from tdms_recording import TdmsSegments
_RESERVED={"con","prn","aux","nul",*(f"com{i}" for i in range(1,10)),*(f"lpt{i}" for i in range(1,10))}
def safe_name(text):
    """Validated user recording name, or "" for the automatic capture_<time> name. A .tdms/.f32 ending is dropped."""
    text=(text or "").strip()
    for ext in (".tdms",".f32"):
        if text.lower().endswith(ext):text=text[:-len(ext)]
    if not text:return ""
    if len(text)>80 or any(ord(ch)<32 or ch in '<>:"/\\|?*' for ch in text) or text!=text.rstrip(" .") or text.split(".")[0].strip().lower() in _RESERVED:
        raise ValueError('Invalid file name. Use up to 80 characters; no  < > : " / \\ | ? *  no trailing dot or space, and not a reserved Windows name.')
    return text

class StatsLog:
    """RMS, min, max and peak of every recorded channel per interval, with timestamp and elapsed seconds.

    Values are in the channel's engineering unit (the same data that is recorded). Each row is stamped with the START
    of its interval: the first row carries the moment logging began (system time) and start_s = 0; end_s is the end of
    the interval. start_s / end_s count recorded samples (exact). The timestamps are PC system-clock time, estimated
    from when each block arrived, not a hardware timestamp. The last partial interval is written when the recording ends.
    """
    # kurtosis is Pearson's (a Gaussian signal gives 3); skewness and std use the whole interval (population form);
    # crest_factor = peak / rms. Skewness, kurtosis and crest factor are left empty when they are undefined (constant signal).
    HEADER=["start_timestamp_local","start_timestamp_utc","start_s","end_s","channel","name","unit","rms","min","max","peak",
            "mean","std","peak_to_peak","crest_factor","skewness","kurtosis","samples"]
    def __init__(self,path,labels,names,units,fs,interval,start_utc):
        self.labels,self.names,self.units,self.fs=labels,names,units,float(fs)
        self.span=max(1,round(self.fs*interval));self.start=start_utc;self.total=0;self.closed=False;self.last_stamp=None
        self.file=pathlib.Path(path).open("x",encoding="utf-8",newline="");self.writer=csv.writer(self.file);self.writer.writerow(self.HEADER);self.file.flush()
        self.reset()
    def reset(self):
        n=len(self.labels);self.sumsq=np.zeros(n);self.low=np.full(n,np.inf);self.high=np.full(n,-np.inf);self.count=0;self.seg_start=None
        self.mean=np.zeros(n);self.m2=np.zeros(n);self.m3=np.zeros(n);self.m4=np.zeros(n)   # running central moments (sums)
    def merge(self,nb,mb,b2,b3,b4):
        """Combine the central moments of a new chunk with the interval so far (Pebay / Chan), safe for large DC offsets."""
        na=self.count
        if na==0:
            self.mean,self.m2,self.m3,self.m4=mb,b2,b3,b4;return
        n=na+nb;d=mb-self.mean
        m4=self.m4+b4+d**4*na*nb*(na*na-na*nb+nb*nb)/n**3+6*d**2*(na*na*b2+nb*nb*self.m2)/n**2+4*d*(na*b3-nb*self.m3)/n
        m3=self.m3+b3+d**3*na*nb*(na-nb)/n**2+3*d*(na*b2-nb*self.m2)/n
        m2=self.m2+b2+d**2*na*nb/n
        self.mean=self.mean+d*nb/n;self.m4,self.m3,self.m2=m4,m3,m2
    def add(self,x):
        pos=0;arrival=datetime.datetime.now(datetime.timezone.utc);n=x.shape[1]
        while pos<n:
            if self.count==0:
                # System time at the first sample of this interval: the first interval starts when logging began,
                # later ones are placed by the arrival time of this block minus the samples still to come in it.
                stamp=self.start if self.total==0 else arrival-datetime.timedelta(seconds=(n-pos)/self.fs)
                self.seg_start=stamp if self.last_stamp is None or stamp>self.last_stamp else self.last_stamp
            take=min(self.span-self.count,n-pos);seg=np.asarray(x[:,pos:pos+take],dtype=np.float64)
            self.sumsq+=np.einsum("ij,ij->i",seg,seg);self.low=np.minimum(self.low,seg.min(axis=1));self.high=np.maximum(self.high,seg.max(axis=1))
            mb=seg.mean(axis=1);dev=seg-mb[:,None];d2=dev*dev
            self.merge(take,mb,d2.sum(axis=1),(d2*dev).sum(axis=1),(d2*d2).sum(axis=1))
            self.count+=take;pos+=take
            if self.count>=self.span:self.emit()
    def emit(self):
        if self.count==0:return
        begin=self.total/self.fs;self.total+=self.count;end=self.total/self.fs;stamp=self.seg_start or self.start;self.last_stamp=stamp
        local=stamp.astimezone().isoformat(timespec="milliseconds");utc=stamp.isoformat(timespec="milliseconds")
        n=self.count;rms=np.sqrt(self.sumsq/n);peak=np.maximum(np.abs(self.low),np.abs(self.high));var=self.m2/n
        with np.errstate(all="ignore"):
            crest=peak/rms;skew=(self.m3/n)/var**1.5;kurt=(self.m4/n)/var**2
        def cell(v):return f"{v:.9g}" if np.isfinite(v) else ""
        for k,label in enumerate(self.labels):
            self.writer.writerow([local,utc,f"{begin:.3f}",f"{end:.3f}",label,self.names[k],self.units[k],f"{rms[k]:.9g}",f"{self.low[k]:.9g}",f"{self.high[k]:.9g}",f"{peak[k]:.9g}",
                                  f"{self.mean[k]:.9g}",f"{np.sqrt(var[k]):.9g}",f"{self.high[k]-self.low[k]:.9g}",cell(crest[k]),cell(skew[k]),cell(kurt[k]),n])
        self.file.flush();self.reset()
    def sync(self):
        if not self.closed:os.fsync(self.file.fileno())
    def close(self):
        if self.closed:return
        try:self.emit()
        finally:self.closed=True;self.file.close()

class EventCapture:
    """Continuous raw-voltage recording; memory use bounded by a source block."""
    def __init__(self,rows,c,fs,folder,seconds,mode,channel,threshold,storage='Raw voltage',durable=False,source='TCP simulator',name='',stats_interval=1.0):
        self.name=safe_name(name);self.data_name=None;self.stats=None;self.stats_name=None
        if stats_interval and not (math.isfinite(stats_interval) and .01<=stats_interval<=3600):raise ValueError("Statistics interval must be 0.01 to 3600 s")
        self.stats_interval=float(stats_interval or 0)
        self.rows=validate(rows);self.ids=[i for i in range(c) if self.rows[i][6]=="1"]
        if channel not in self.ids:raise ValueError("Trigger channel must be available and enabled")
        if not math.isfinite(fs) or not 1<=fs<=1e6 or not .05<=seconds<=86400:raise ValueError("Invalid rate or duration (0.05–86400 s)")
        if storage not in ("Raw voltage","TDMS engineering"):raise ValueError("Invalid recording format")
        self.storage=storage;self.durable=durable;self.source=source;self.tdms=None;self.committed_bytes=0;self.committed_count=0
        self.fs=fs;self.channel=channel;self.target=round(fs*seconds);self.count=0
        if self.target<1:raise ValueError("Duration too short")
        self.folder=pathlib.Path(folder).expanduser().resolve();self.folder.mkdir(parents=True,exist_ok=True)
        self.bytes_required=self.target*len(self.ids)*4
        if storage=="TDMS engineering":self.bytes_required+=max(65536,self.target//max(1,round(fs*.05))*len(self.ids)*256)
        if shutil.disk_usage(self.folder).free<self.bytes_required+64*1024**2:raise OSError(f"Insufficient disk: need {self.bytes_required/1e9:.3f} GB plus reserve")
        self.trigger=Trigger(mode,threshold);self.state="ARMED";self.first=None;self.run=None;self.path=None;self.file=None;self.reason="";self.last_checkpoint=0.;self.last_sine=None;self.start_datetime_utc=None;self.start_datetime_local=None
    def metadata(self):
        return {"format":"VIB-tdms-1" if self.tdms is not None or self.storage=="TDMS engineering" else "VIB-raw-1","source":self.source,"start_datetime_utc":self.start_datetime_utc,"start_datetime_local":self.start_datetime_local,"start_time_basis":"workstation capture start (not hardware sample timestamp)","state":self.state,"reason":self.reason,"run":self.run,"first_sample":self.first,"next_sample":None if self.first is None else self.first+(self.committed_count if self.storage=="TDMS engineering" else self.count),"sample_rate_hz":self.fs,"samples_per_channel":self.committed_count if self.storage=="TDMS engineering" else self.count,"target_samples_per_channel":self.target,"channel_ids":[self.rows[i][0] for i in self.ids],"layout":"TDMS channels" if self.storage=="TDMS engineering" else "sample-major","dtype":"<f4","input_unit":"engineering" if self.storage=="TDMS engineering" else "V","committed_bytes":self.committed_bytes,"trigger":{"mode":self.trigger.mode,"channel":self.rows[self.channel][0],"threshold_engineering":self.trigger.threshold},"setup":"channels.csv","statistics":None if not self.stats_name else {"file":self.stats_name,"interval_s":self.stats_interval,"unit":"channel engineering unit"},"data":self.data_name or ("waveform.tdms" if self.storage=="TDMS engineering" else "voltage.f32")}
    def checkpoint(self):
        if not self.path:return
        if self.stats is not None:
            try:self.stats.sync()
            except (OSError,ValueError):pass
        tmp=self.path/"event.json.tmp"
        with tmp.open("w",encoding="utf-8") as f:
            json.dump(self.metadata(),f,indent=2,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,self.path/"event.json")
        self.last_checkpoint=time.monotonic()
    def new_folder(self,now):
        if not self.name:
            p=self.folder/("capture_"+now.strftime("%Y%m%dT%H%M%S")+"_"+uuid.uuid4().hex[:10]);p.mkdir();return p
        # Never overwrite an earlier recording: name, name_2, name_3 ...
        for n in range(1,1000):
            p=self.folder/(self.name if n==1 else f"{self.name}_{n}")
            try:p.mkdir();return p
            except FileExistsError:continue
        raise OSError(f"Too many recordings named {self.name}")
    def begin(self,raw,start):
        self.first=raw.first+start;self.run=raw.run
        now=datetime.datetime.now(datetime.timezone.utc);self.start_datetime_utc=now.isoformat();self.start_datetime_local=now.astimezone().isoformat()
        p=self.new_folder(now);self.path=p
        tdms=self.storage=="TDMS engineering"
        # A user name also names the data file; otherwise the fixed default names are kept.
        self.data_name=(p.name+(".tdms" if tdms else ".f32")) if self.name else ("waveform.tdms" if tdms else "voltage.f32")
        save(p/"channels.csv",self.rows)
        with (p/"channels.csv").open("r+b") as setup:setup.flush();os.fsync(setup.fileno())
        if self.stats_interval:
            self.stats_name=(p.name+"_stats.csv") if self.name else "statistics.csv"
            self.stats=StatsLog(p/self.stats_name,[self.rows[i][0] for i in self.ids],[self.rows[i][1] for i in self.ids],[self.rows[i][3] for i in self.ids],self.fs,self.stats_interval,now)
        if tdms:
            self.file=(p/self.data_name).open("x+b",buffering=0);self.tdms=TdmsSegments(self.file,self.rows,self.ids,self.fs,self.first,self.run)
            self.flush_data()
        else:self.file=(p/self.data_name).open("xb",buffering=0)
        self.state="CAPTURING";self.checkpoint()
    def feed(self,raw,engineering,manual=False):
        if self.state not in ("ARMED","CAPTURING"):return None
        start=0;event=None
        if self.state=="ARMED":
            start=self.trigger.find(engineering[self.channel],manual)
            if start is None:return None
            self.begin(raw,start);event=self.first
        if raw.run!=self.run or raw.fs!=self.fs or raw.first+start!=self.first+self.count:raise ValueError("Recording discontinuity")
        n=min(self.target-self.count,raw.data.shape[1]-start)
        if n:
            if self.tdms is not None:self.tdms.write(engineering[self.ids,start:start+n])
            else:
                block=np.ascontiguousarray(raw.data[self.ids,start:start+n].T,dtype="<f4");view=memoryview(block).cast("B")
                while view:
                    written=self.file.write(view)
                    if not written:raise OSError("Short recording write")
                    view=view[written:]
            if self.stats is not None:self.stats.add(engineering[self.ids,start:start+n])
            self.count+=n
        if self.count==self.target:self.finish("COMPLETE")
        elif self.durable or self.tdms is not None or time.monotonic()-self.last_checkpoint>=5.:
            self.flush_data();self.checkpoint()
        return event
    def flush_data(self):
        self.file.flush();os.fsync(self.file.fileno());self.committed_bytes=self.file.tell();self.committed_count=self.count
    def store_sine(self,result):
        if result is None or self.path is None or self.state not in ("CAPTURING","COMPLETE"):return
        info,rows=result
        if info.center_sample<self.first or info.center_sample>=self.first+self.count or info.next_sample==self.last_sine:return
        p=self.path/"sine_response.csv";new=not p.exists()
        with p.open("a",encoding="utf-8",newline="") as file:
            w=csv.writer(file);fields=rows.dtype.names
            if new:w.writerow(["run","center_sample","frequency_hz","sweep_hz_per_s","bandwidth_hz","channel",*fields])
            for i in self.ids:w.writerow([self.run,info.center_sample,info.frequency_hz,info.sweep_hz_per_s,info.bandwidth_hz,self.rows[i][0],*[rows[i][k] for k in fields]])
        self.last_sine=info.next_sample
    def finish(self,state,reason=""):
        if self.state in ("COMPLETE","INCOMPLETE","CANCELLED","FAULT"):return
        try:
            if self.stats is not None:
                try:self.stats.close()
                except OSError:pass   # a statistics problem must never stop the waveform recording from closing cleanly
            if self.file:
                try:
                    if self.tdms is not None:self.tdms.close()
                    if state!="FAULT":self.flush_data()
                finally:self.file.close();self.file=None
            self.state=state;self.reason=reason
            if self.path:self.checkpoint()
        except Exception as exc:
            self.state="FAULT";self.reason=str(exc)
            # Preserve the old manifest if checkpoint replacement fails.
            try:
                if self.path:self.checkpoint()
            except Exception:pass
            raise
    def cancel(self,reason="Stopped before target sample count"):
        self.finish("CANCELLED" if self.state=="ARMED" else "INCOMPLETE",reason)
    def fail(self,reason):
        self.finish("FAULT",str(reason))
    def status(self):return self.state,self.committed_count if self.storage=="TDMS engineering" else self.count,self.target,str(self.path or self.reason)
