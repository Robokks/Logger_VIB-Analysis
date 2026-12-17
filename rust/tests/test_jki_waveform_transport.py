import pathlib,sys
from types import SimpleNamespace
import numpy as np

sys.path.insert(0,str(pathlib.Path(__file__).parents[1]/"python"))
from jki_waveform_transport import WaveformFrames


def message(t0, channels=2, samples=4, dt=.001):
    waves=tuple(SimpleNamespace(t0=t0,dt=dt,y=tuple(np.arange(samples)+ch)) for ch in range(channels))
    return SimpleNamespace(arguments=waves)


def test_converts_synchronized_waveforms_to_channel_major_frames():
    convert=WaveformFrames(run=7)
    first=convert.convert(message(10.0))
    # Arrival/t0 jitter does not imply a missing waveform block.
    second=convert.convert(message(10.4))
    assert first.run==7 and first.seq==0 and first.first==0 and first.fs==1000
    assert first.data.shape==(2,4) and first.data.dtype==np.float32
    assert second.seq==1 and second.first==4


def test_rejects_unsynchronized_channels():
    convert=WaveformFrames(run=1)
    bad=message(0)
    bad.arguments[1].t0=.001
    try:convert.convert(bad)
    except ValueError as exc:assert "synchronized" in str(exc)
    else:raise AssertionError("unsynchronized waveform accepted")
