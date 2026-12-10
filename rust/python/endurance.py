"""Paced synthetic DLL benchmark. Windows x64; no NI hardware qualification."""
import argparse, collections, ctypes as C, json, math, os, pathlib, platform, sys, time
import numpy as np
import psutil
U32,U64,SZ,D,P=C.c_uint32,C.c_uint64,C.c_size_t,C.c_double,C.c_void_p
FP,DP=C.POINTER(C.c_float),C.POINTER(D)
class Info(C.Structure):
    _fields_=[(k,U64) for k in ("first_sample","next_sample","processed_blocks","missing_samples","discontinuities","invalid_blocks")]+[("spectrum_valid",U32),("reserved",U32)]
class MultiInfo(C.Structure):
    _fields_=[("stream",Info),("segments",U64),("window_first",U64),("averaged",U32),("reserved",U32)]
class Stats(C.Structure):
    _fields_=[(k,D) for k in ("mean","rms","minimum","maximum","peak")]
class Meta(C.Structure):
    _fields_=[(k,U64) for k in ("run_id","first_sample","next_sample","dropped_samples","trigger_sample")]+[("sample_rate",D)]+[(k,U32) for k in ("channels","samples","flags","reserved")]
def bind(lib,name,ret,args):
    f=getattr(lib,name);f.restype=ret;f.argtypes=args;return f
def load(path=None):
    p=path or os.environ.get("VE_DLL_PATH") or pathlib.Path(__file__).resolve().parents[1]/"target/release/vibration_engine.dll"
    return C.CDLL(str(pathlib.Path(p).resolve()))
class Histogram:
    """Fixed-size latency histogram (1 ms buckets), no growth with duration."""
    def __init__(self):
        self.bins=np.zeros(60001,dtype=np.uint64);self.count=0;self.max_ms=0.
    def add(self,seconds):
        ms=max(0.,seconds*1000);self.max_ms=max(self.max_ms,ms)
        self.bins[min(60000,int(ms))]+=1;self.count+=1
    def report(self):
        cumulative=np.cumsum(self.bins)
        def q(p):
            if not self.count:return None
            k=int(np.searchsorted(cumulative,math.ceil(self.count*p),side="left"))
            return min(self.max_ms,k+1) if k<60000 else self.max_ms
        return {"count":self.count,"p50_upper_ms":q(.5),"p95_upper_ms":q(.95),"p99_upper_ms":q(.99),"max_ms":self.max_ms}
def run(channels=128,seconds=600.,profile="selected",block=5120,fs=102400.,fft=2048,depth=16,dll=None,raw=None,max_lag_ms=1000.):
    period=block/fs
    total=round(seconds/period)
    if channels not in (128,160) or total<1 or total>2_000_000 or abs(total*period-seconds)>1e-7 or profile not in ("selected","multi"):
        raise ValueError("Use 128/160 channels, whole blocks, <=2 million blocks, selected or multi")
    lib=load(dll)
    sim_create=bind(lib,"ve_sim_create",P,[U32,D,U32,U64])
    sim_reset=bind(lib,"ve_sim_reset",C.c_int32,[P,U64,U64])
    sim_generate=bind(lib,"ve_sim_generate",C.c_int32,[P,U32,C.c_int32,FP,SZ,C.POINTER(Meta)])
    sim_destroy=bind(lib,"ve_sim_destroy",None,[P])
    sim=sim_create(channels,fs,block,72)
    if not sim:raise RuntimeError("sim create failed")
    engine=None;f=None
    try:
        if sim_reset(sim,1,0)!=0:raise RuntimeError("sim reset")
        if profile=="selected":
            create=bind(lib,"ve_create",P,[U32,D,U32,U32,U32,U32,U32])
            submit=bind(lib,"ve_submit",C.c_int32,[P,U64,U32,FP,SZ])
            read=bind(lib,"ve_read",C.c_int32,[P,C.POINTER(Info),C.POINTER(Stats),SZ,DP,DP,DP,SZ])
            destroy=bind(lib,"ve_destroy",None,[P]);engine=create(channels,fs,fft,block,depth,0,1)
            info=Info();bins=fft//2+1;frequency=np.empty(bins)
        else:
            create=bind(lib,"ve_multi_create",P,[U32,D,U32,U32,U32,U32,U32,U32,U32])
            submit=bind(lib,"ve_multi_submit",C.c_int32,[P,U64,U32,FP,SZ])
            read=bind(lib,"ve_multi_read",C.c_int32,[P,C.POINTER(MultiInfo),C.POINTER(Stats),SZ,DP,DP,SZ])
            destroy=bind(lib,"ve_multi_destroy",None,[P]);engine=create(channels,fs,fft,fft,block,depth,1,1,0)
            info=MultiInfo();bins=channels*(fft//2+1)
        if not engine:raise RuntimeError("DSP create failed")
        x=np.empty((channels,block),dtype=np.float32);p=x.ctypes.data_as(FP);meta=Meta()
        stats=(Stats*channels)();amp=np.empty(bins);psd=np.empty(bins)
        ap=amp.ctypes.data_as(DP);pp=psd.ctypes.data_as(DP)
        if raw:
            # Exclusive create: never overwrite an existing capture. Raw synthetic f32 only.
            f=open(raw,"xb",buffering=0)
        proc=psutil.Process();rss_start=proc.memory_info().rss;rss_peak=rss_start
        cpu_start=time.process_time();latency=Histogram();jitter=Histogram();generation=Histogram()
        accepted=0;full=0;processed=0;high=0;raw_bytes=0
        pending=collections.deque();last_info=Info();t0=time.perf_counter();last_mem=t0
        def poll():
            nonlocal processed,last_info,rss_peak,last_mem
            if profile=="selected":
                rc=read(engine,C.byref(info),stats,channels,frequency.ctypes.data_as(DP),ap,pp,bins);s=info
            else:
                rc=read(engine,C.byref(info),stats,channels,ap,pp,bins);s=info.stream
            if rc not in (0,-4):raise RuntimeError(f"read {rc}")
            now=time.perf_counter()
            if s.processed_blocks<processed or s.processed_blocks>accepted:raise RuntimeError("invalid processed count")
            while pending and pending[0][0]<=s.processed_blocks:
                _,submitted=pending.popleft();latency.add(now-submitted)
            processed=s.processed_blocks;last_info=Info.from_buffer_copy(s)
            if now-last_mem>=1.:
                rss_peak=max(rss_peak,proc.memory_info().rss);last_mem=now
        for i in range(total):
            target=t0+i*period
            while True:
                delay=target-time.perf_counter()
                if delay<=0:break
                poll();time.sleep(min(.002,max(0.,delay)))
            now=time.perf_counter();jitter.add(now-target)
            if sim_generate(sim,block,-1,p,x.size,C.byref(meta))!=0 or meta.first_sample!=i*block or meta.flags!=0:
                raise RuntimeError("sim generation/index failure")
            generation.add(time.perf_counter()-now)
            if f:
                view=memoryview(x).cast("B")
                while view:
                    written=f.write(view)
                    if not written:raise IOError("short raw write")
                    raw_bytes+=written;view=view[written:]
            submitted=time.perf_counter();rc=submit(engine,meta.first_sample,block,p,x.size)
            if rc==0:
                accepted+=1;pending.append((accepted,submitted));high=max(high,len(pending))
            elif rc==-2:full+=1
            else:raise RuntimeError(f"submit {rc}")
            poll()
        end=t0+seconds
        while time.perf_counter()<end or pending:
            if time.perf_counter()>end+max(5.,max_lag_ms/1000):
                break
            poll();time.sleep(.001)
        if f:os.fsync(f.fileno())
        elapsed=time.perf_counter()-t0;rss_peak=max(rss_peak,proc.memory_info().rss)
        expected=total*block*channels*4
        observed=processed*block*channels*4
        valid=(accepted==total and processed==total and full==0 and not pending
               and last_info.next_sample==total*block and last_info.missing_samples==0
               and last_info.discontinuities==0 and last_info.invalid_blocks==0
               and bool(last_info.spectrum_valid) and all(math.isfinite(v.rms) for v in stats)
               and jitter.max_ms<=max_lag_ms and latency.max_ms<=max_lag_ms
               and elapsed<=seconds+max_lag_ms/1000 and (not raw or raw_bytes==expected))
        return {"passed":valid,"qualification":"synthetic only","profile":profile,"channels":channels,
                "fs":fs,"block_samples":block,"fft_len":fft,"overlap_percent":0 if profile=="multi" else None,
                "queue_depth":depth,"duration_requested_s":seconds,"elapsed_s":elapsed,
                "target_MB_s":channels*fs*4/1e6,"processed_MB_s":observed/elapsed/1e6,
                "generated_bytes":expected,"processed_bytes":observed,"raw_bytes":raw_bytes,
                "submitted_blocks":total,"accepted_blocks":accepted,"processed_blocks":processed,
                "full_rejections":full,"unprocessed_blocks":accepted-processed,
                "missing_samples_per_channel":last_info.missing_samples,"invalid_blocks":last_info.invalid_blocks,
                "discontinuities":last_info.discontinuities,"pending_high_water_upper_bound":high,
                "latency_poll_observed":latency.report(),"pacing_lateness":jitter.report(),"generation_time":generation.report(),
                "max_lag_ms":max_lag_ms,"process_cpu_percent_one_core":100*(time.process_time()-cpu_start)/elapsed,
                "rss_start_bytes":rss_start,"rss_peak_sampled_bytes":rss_peak,"rss_end_bytes":proc.memory_info().rss,
                "platform":platform.platform(),"python":platform.python_version(),"logical_cpus":os.cpu_count(),
                "hardware":"NOT RUN","labview":"NOT RUN","24_hour":"NOT RUN" if seconds<86400 else "manual synthetic run only"}
    finally:
        if f:f.close()
        if engine:destroy(engine)
        sim_destroy(sim)
def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--channels",type=int,choices=[128,160],default=128)
    a.add_argument("--seconds",type=float,default=600.)
    a.add_argument("--profile",choices=["selected","multi"],default="selected")
    a.add_argument("--fft",type=int,default=2048)
    a.add_argument("--max-lag-ms",type=float,default=1000.)
    a.add_argument("--dll");a.add_argument("--raw");a.add_argument("--report",default="endurance-report.json")
    args=a.parse_args()
    report=run(channels=args.channels,seconds=args.seconds,profile=args.profile,fft=args.fft,dll=args.dll,raw=args.raw,max_lag_ms=args.max_lag_ms)
    pathlib.Path(args.report).write_text(json.dumps(report,indent=2),encoding="utf-8");print(json.dumps(report,indent=2))
    return 0 if report["passed"] else 1
if __name__=="__main__":sys.exit(main())
