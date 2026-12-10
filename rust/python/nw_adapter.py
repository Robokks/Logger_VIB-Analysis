"""Experimental existing nwstreams read_raw adapter. Controller metadata is separate."""
import ctypes as C
import numpy as np
def read_array(reader,dll,channels,samples,kind=0,timeout=5):
    raw=reader.read_raw(timeout=timeout)
    f=dll.ve_ns_decode_array
    f.argtypes=[C.c_uint32,C.POINTER(C.c_uint8),C.c_size_t,C.POINTER(C.c_float),C.c_size_t]
    f.restype=C.c_int32
    x=np.empty((channels,samples),dtype=np.float32)
    b=(C.c_uint8*len(raw)).from_buffer_copy(raw)
    if f(kind,b,len(raw),x.ctypes.data_as(C.POINTER(C.c_float)),x.size)!=0:
        raise ValueError("Invalid array or unexpected count")
    return x
