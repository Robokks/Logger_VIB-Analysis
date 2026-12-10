"""Synthetic live waveform/FFT demo. No NI driver or live hardware connection."""
import argparse,queue,threading,time
import numpy as np
from vibration import load_dll,Simulator,MultiEngine
FS=102400.;BLOCK=5120;FFT=2048
def frames(channels,dll=None,limit=None,stop=None):
    lib=load_dll(dll)
    with Simulator(lib,channels,FS,BLOCK) as sim, MultiEngine(lib,channels,FS,FFT,max_block=BLOCK) as dsp:
        for c in range(channels):sim.configure(c,frequency=1000.+50*(c%20),peak=1.+.01*c)
        sim.reset();t0=time.monotonic();i=0
        while (limit is None or i<limit) and (stop is None or not stop.is_set()):
            target=t0+i*BLOCK/FS
            delay=target-time.monotonic()
            if delay>0:
                if stop is not None and stop.wait(delay):break
                if stop is None:time.sleep(delay)
            x,m=sim.generate(BLOCK)
            if not dsp.submit(m.first_sample,x):raise RuntimeError("DSP queue full")
            i+=1
            r=dsp.wait(i,timeout=5.)
            if r["info"].stream.next_sample!=m.next_sample:raise RuntimeError("Unexpected sample index")
            yield x,m,r
def headless(channels,blocks,dll=None):
    count=0
    for x,m,r in frames(channels,dll,blocks):
        if r["amplitude"] is None:raise RuntimeError("No FFT result")
        expected=np.arange(channels)%20+20
        np.testing.assert_array_equal(r["amplitude"].argmax(axis=1),expected)
        count+=1
    if count!=blocks:raise RuntimeError("Incomplete demo")
    print(f"Synthetic demo: {count} blocks, {channels} channels, FFT peak checks passed")
def gui(channels,dll=None):
    import tkinter as tk
    from tkinter import ttk
    root=tk.Tk();root.title("Vibration Engine — synthetic live demo");root.geometry("1000x680")
    root.columnconfigure(0,weight=1);root.rowconfigure(2,weight=1);root.rowconfigure(3,weight=1)
    bar=ttk.Frame(root,padding=10);bar.grid(row=0,column=0,sticky="ew")
    ttk.Label(bar,text="Synthetic acquisition | 102.4 kHz | 50 ms blocks").pack(side="left")
    selection=ttk.Combobox(bar,state="readonly",values=[str(i+1) for i in range(channels)],width=7);selection.current(0);selection.pack(side="right")
    status=tk.StringVar(value="Starting");ttk.Label(root,textvariable=status,padding=8).grid(row=1,column=0,sticky="ew")
    wave=tk.Canvas(root,bg="#111827",highlightthickness=0);wave.grid(row=2,column=0,sticky="nsew",padx=10,pady=5)
    spec=tk.Canvas(root,bg="#111827",highlightthickness=0);spec.grid(row=3,column=0,sticky="nsew",padx=10,pady=5)
    stop=threading.Event();latest=queue.Queue(maxsize=1)
    def offer(obj):
        try:latest.put_nowait(obj)
        except queue.Full:
            try:latest.get_nowait()
            except queue.Empty:pass
            try:latest.put_nowait(obj)
            except queue.Full:pass
    def worker():
        try:
            for f in frames(channels,dll,stop=stop):offer(f)
        except Exception as exc:offer(exc)
    thread=threading.Thread(target=worker,daemon=True);thread.start()
    last=None
    def draw(canvas,y,title,axis,symmetric=False):
        canvas.delete("all");w=max(100,canvas.winfo_width());h=max(100,canvas.winfo_height())
        l,t,r,b=45,32,w-15,h-25
        low=float(np.min(y));high=float(np.max(y))
        if symmetric:high=max(abs(low),abs(high),1e-9);low=-high
        if high-low<1e-12:high=low+1.
        canvas.create_text(l,14,text=title,anchor="w",fill="#f9fafb",font=("Segoe UI",11,"bold"))
        for i in range(5):
            yy=t+(b-t)*i/4;canvas.create_line(l,yy,r,yy,fill="#374151");canvas.create_text(l-4,yy,text=f"{high-(high-low)*i/4:.2g}",anchor="e",fill="#d1d5db")
        if len(y)>1:
            coords=[]
            for i,v in enumerate(y):coords.extend([l+(r-l)*i/(len(y)-1),b-(b-t)*(float(v)-low)/(high-low)])
            canvas.create_line(*coords,fill="#38bdf8",width=1.5)
        canvas.create_text((l+r)/2,h-9,text=axis,fill="#d1d5db")
    def tick():
        nonlocal last
        try:last=latest.get_nowait()
        except queue.Empty:pass
        if isinstance(last,Exception):status.set(str(last))
        elif last is not None:
            x,m,r=last;c=max(0,selection.current());a=r["amplitude"]
            draw(wave,x[c,:1024],f"CH {c+1:03d} — time waveform","0–10 ms",True)
            if a is not None:
                draw(spec,a[c,:201],f"CH {c+1:03d} — FFT peak amplitude","0–10 kHz")
                status.set(f"Samples/ch {m.next_sample:,} | RMS {r['stats']['rms'][c]:.4f} | Peak {r['frequency'][a[c].argmax()]:.1f} Hz | synthetic")
        if not stop.is_set():root.after(50,tick)
    def close():
        stop.set();root.destroy()
    root.protocol("WM_DELETE_WINDOW",close);tick();root.mainloop();stop.set();thread.join(timeout=6)
def main():
    p=argparse.ArgumentParser();p.add_argument("--channels",type=int,default=8,choices=range(1,161))
    p.add_argument("--headless",action="store_true");p.add_argument("--blocks",type=int,default=4);p.add_argument("--dll")
    a=p.parse_args()
    if a.headless:headless(a.channels,a.blocks,a.dll)
    else:gui(a.channels,a.dll)
if __name__=="__main__":main()
