"""npTDMS segments on a caller-owned file, with explicit durable checkpoints."""
import numpy as np
from nptdms import TdmsWriter,RootObject,GroupObject,ChannelObject
class TdmsSegments:
    def __init__(self,file,rows,ids,fs,first,run):
        self.file=file;self.writer=TdmsWriter(file);self.writer.open();self.ids=ids;self.names=[rows[i][0] for i in ids]
        objects=[RootObject(properties={"format":"VIB-tdms-1","source_run":str(run),"first_sample":str(first),"sample_rate_hz":float(fs)}),GroupObject("Waveforms")]
        for i in ids:
            r=rows[i];objects.append(ChannelObject("Waveforms",r[0],np.empty(0,np.float32),properties={"unit_string":r[3],"user_name":r[1],"direction":r[2],"calibration_factor":float(r[4]),"offset":float(r[5]),"sensitivity_v_per_unit":float(r[7]),"wf_increment":1/fs,"wf_start_offset":0.,"wf_samples":0,"source_channel":r[0],"engineering_units":True}))
        self.writer.write_segment(objects)
    def write(self,data):
        x=np.asarray(data,dtype=np.float32)
        if x.ndim!=2 or len(x)!=len(self.names) or not np.isfinite(x).all():raise ValueError("Invalid engineering waveform")
        self.writer.write_segment([ChannelObject("Waveforms",name,np.ascontiguousarray(y)) for name,y in zip(self.names,x)])
    def close(self):self.writer.close()
