# Phase 14 — software release candidate and physical acceptance matrix
Version 0.2.0-rc.1, Windows x64, C ABI 1. This is not a production release or customer FAT/SAT certification. Each phase is merged only after its own branch and PR Windows DLL and Python tests pass; see DEVELOPMENT_PLAN.md for exact results. Separate 600-second synthetic job must be assessed by its actual report. 24-hour run remains NOT RUN. The software provides DSP kernels and example integration, not the entire instrument, offline data viewer or customer dashboard.

## Requirements traceability
| Requirement | Code / evidence | Qualification |
|---|---|---|
| Bounded waveform ingest, stats, FFT/PSD, overlap, window and averaging | lib.rs, multi.rs, python_dll_test.py | Synthetic numerical regression only |
| CSD/FRF/phase/coherence/correlation | multi.rs | Synthetic reference-channel numerical regression |
| Sine tracking and filtered/broadband amplitude | sine.rs, test_sine_dll.py | Synthetic up/down sweep; nominal Gaussian bandwidth; reference loss |
| Transient/SRS damping and primary/residual | shock.rs, test_shock_dll.py | Synthetic SciPy oracle; physical instrument correlation NOT RUN |
| Fractional octave/band RMS | octave.rs | FFT power integration, not IEC class-certified filter bank |
| Butterworth/Bessel filters | filters.rs | SciPy causal response; offline zero-phase not implemented |
| Calculus/math/detrend/edit | math.rs | Synthetic reference; long-duration integration drift NOT RUN |
| Peak/cursor/envelope/waterfall | display.rs | Synthetic; production plotting/reporting pending |
| Network Streams | network.rs, nw_adapter.py | Public DBL capture and loopback; live LabVIEW NOT RUN; SGL inferred; no automatic locator/reconnect or command/status multiplexing; metadata absent in bare arrays |
| 128/160 simulator and trigger | simulator.rs | Analytic waveforms and simulated faults; physical trigger NOT RUN |
| 600 s data flow | endurance.py | See separate measured workflow; no hardware inference |
| 24 h endurance | endurance.py | NOT RUN |
| Python integration and portable SDK | vibration.py, live_demo.py, package_windows.py | Headless synthetic smoke, actual GUI visual acceptance and private logger integration NOT RUN |
| LabVIEW DLL CLFN and DAQmx | LABVIEW_INTEGRATION.md | NOT RUN; no actual VI created |
| Hardware synchronization, calibration, channel expansion, sensor compliance, phase accuracy, IEPE/TEDS | Physical system | NOT RUN |
| Raw recording, power-loss recovery, pretrigger, redundant PCs | Acquisition controller and recorder | NOT RUN / controller implementation pending |
| UFF58/58B/MATLAB and Word/PDF interactive plots, offline processing, user routines, license/installer | Full workstation app | Not implemented by this DLL; separate software scope |

## Security / failure mode review
- FFI is unsafe by design: lengths and null inputs checked where possible, but cannot validate arbitrary pointer validity, alignment, lifetime or overlapping buffers. Serialized handles and nonoverlap are caller responsibilities. No concurrent destroy; no safety control.
- Bounded acquisition queues, waterfall ring and C7 frames limit selected memory usage; allocator OOM and worker panics are not proven recoverable; large valid FFT/SRS requests can still consume substantial CPU/RAM. Validate configuration and run on isolated worker; keep raw recording independent.
- Native NI protocol is reverse engineered, unauthenticated and unencrypted. Isolate trusted test network, firewall to explicit endpoints, no untrusted Internet exposure. TCP timeout is not a complete hostile-peer or resource exhaustion defense. No automated network security penetration test. Reconnect and authoritative gap detection must be implemented/tested with controller metadata. Prefer NI-supported bridge when qualification fails.
- Package manifest uses SHA256 for integrity, not signature/authenticity. Release candidate is unsigned; offline deployment needs trusted source, reviewed dependency versions, dependency vulnerability audit and approved code signing/installer. CI records dependency tree and Windows DLL dependencies; no claim of comprehensive CVE or penetration audit.
- DSP outputs may be stale/invalid after gaps, queue pressure, reference loss, NaNs or saturation. Monitor status flags and sequence indices; never treat invalid ratios or unavailable results as measured zero. Verify scale, units and sample rate at acquisition boundary.
- Do not modify raw acquisition files through derived-data operations. Separate recording, failover and recovery validation pending.

## Windows workstation smoke (user procedure)
1. Download the passing Windows SDK artifact from GitHub Actions, extract the inner vibration-engine-windows-x64.zip to a new folder. Verify its manifest before running. From extracted root: py -3.12 -m pip install -r python/requirements.txt; py -3.12 python/live_demo.py --headless --channels 128 --blocks 4; repeat 160. Run py -3.12 python/live_demo.py --channels 8 for visual inspection; test channel selection, responsive plots and closing/restarting.
2. Confirm Windows 11 x64, LabVIEW x64, supported NI-DAQmx/runtime, available RAM and disk, installed runtime dependencies. Record workstation and PXI configuration, drivers, exact DLL commit/hash, timestamps and test operator.
3. LabVIEW CLFN: follow LABVIEW_INTEGRATION.md. Load DLL, ABI 1, pointer-sized handles, SGL channel-major arrays, exact element counts. First generate known sine in LabVIEW without DAQ; compare RMS/FFT peak and phase with Python reference. Test create/submit/read/destroy, invalid config and queue pressure; document errors. NOT RUN.

## Physical FAT/SAT procedure (all NOT RUN)
1. In NI MAX confirm both chassis, all installed modules, timing reference and supported synchronization topology. Verify actual PXIe-4499 channel configuration, clocks, IEPE compliance/excitation, calibration and TEDS against approved hardware requirement. Record configuration and calibrated source.
2. Connect same known reference to synchronized channels, acquire 128 at 102.4 kS/s/ch then 160 where installed. Verify sample count/index continuity and clock alignment, amplitude, noise and phase across chassis over required frequency range; validate better than 1 degree through 10 kHz against approved calibrated method. Do not infer this from simulator phase.
3. Exercise manual and positive/negative trigger with known transient at block boundary and within block; compare hardware trigger sample index and exact pre/post-trigger samples against raw capture. Test pretest live view, invalid channel and event reset. Record results.
4. Record all enabled channels at full rate for at least 600 s in each required acquisition mode, controller-local primary TDMS plus workstation analysis. Check expected sample count, timestamps, channel order and calibrated values; compare data recovered with original input. 128 float32 31.457 GB/600 s, 160 39.322 GB, plus metadata. Validate controller DSP allocation and throughput separately.
5. Test approved LabVIEW Network Streams bridge first, then optional native reader with exact endpoint, data type, block size and authoritative metadata. Compare sent/received sequence/sample indexes, credit occupancy, loss, sustained rate and latency. Test partial frames, disconnect/reconnect, controller restart and workstation restart. Native SGL endpoint and automatic reconnect are NOT RUN. Do not claim lossless network based solely on synthetic loopback.
6. With raw recording active and authorized safe test configuration, unplug network, terminate workstation application and simulate controlled power failure. Verify primary recording continues when controller healthy; recover up to last committed valid sample when controller fails. Verify file repair and metadata, no silent truncation or overwrite. Do not conduct uncontrolled power failure on live safety-critical system.
7. Verify primary/standby workstations can view data; one authorized control owner, explicit failover, no duplicate commands or lost acknowledgments, alarm and state recovery. Test logging, trigger, report, export, calibration and offline/online numerical correlation against instrument vendor reference. All NOT RUN.
8. Perform 24-hour run on intended Windows workstation after 600-second qualification. From SDK root: py -3.12 python/endurance.py --channels 128 --seconds 86400 --profile multi --report soak-128.json; repeat 160 where required. Keep PC awake. Record accepted/processed samples, full rejects, latency, RSS, CPU, temperatures, storage free space and driver versions. This is synthetic, not physical FAT. Separately repeat actual 24h acquisition/recording with hardware, sufficient disk (128 ~4.53 TB/day; 160 ~5.66 TB/day raw f32), monitoring and approved recovery procedure. No 24-hour test is marked passed.

## Release decision
Software candidate requires green Windows branch and PR workflows: Rust tests, compiled DLL Python tests, native C ABI layout/call smoke, all declared exports, package hash verification, extracted ZIP smoke and dependency inventory. Actual production sign-off is blocked by the physical and application-level items above. Record evidence for each gate; if any fail, fix and repeat on the exact new commit. No Linux target.
