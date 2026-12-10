# Streaming DSP engine v0.1.0

First implementation: bounded asynchronous waveform submission, block statistics for all channels, sample-index continuity tracking, selected-channel rolling FFT and PSD, periodic Hann and rectangular windows, portable C ABI.

Input: channel-major contiguous native-endian float32 samples, calibrated engineering units supplied by the caller. Every block carries the first synchronized sample index. FFT uses the latest complete contiguous window, NOT overlapping multi-window averaging; a gap resets the window. Statistics are per acquisition block. Spectrum is single-sided peak amplitude and PSD (units²/Hz). Latest snapshot is for visualization, not lossless archival. The engine does not change acquisition or trigger timing. No NI connection in this crate.

Build:
    cd rust
    cargo test
    cargo build --release

Windows output: target/release/vibration_engine.dll. Linux: target/release/libvibration_engine.so. ABI in include/vibration_engine.h. Python can call via ctypes (CDLL); LabVIEW can call through Call Library Function Node. The caller must keep a live handle and ensure all calls finish before destroy. The engine makes one owned copy per accepted block and returns FULL when analysis cannot keep up; caller must handle rejection, report it and preserve the independent raw recording. Incomplete windows do not produce a valid spectrum. Configuration is immutable for this milestone; recreate at a run boundary. Invalid or out-of-order blocks increment invalid_blocks; future sample gaps are visible in missing_samples. A dropped final block requires caller-side FULL accounting.

Next: all-channel parallel FFT/overlap and averaged spectra, reference-channel CSD/FRF/coherence, sine sweep tracking, shock/SRS, filters and waveform display envelope, Python/native Network Streams adapter, data format negotiation and throughput/endurance benchmarks. No hardware or real-time deadline qualification is claimed by these unit tests.
