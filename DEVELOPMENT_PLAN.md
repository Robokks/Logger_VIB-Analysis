# Rust Vibration Engine — development and qualification plan

## Objective

A reusable live vibration analysis library for a workstation application. Real-time ingestion and analysis are the primary workload; offline reprocessing reuses the same numerical kernels. The acquisition controller owns hardware timing, authoritative trigger, pre-trigger capture and primary raw recording. No private logger code or customer documents are published here.

## Architecture and interfaces

- LabVIEW: hardware configuration, synchronized NI-DAQmx acquisition, sample index and timestamp, channel configuration/calibration, trigger/arm/stop, local raw TDMS recorder and recovery, Network Stream writer, controller diagnostics.
- Rust: bounded streaming receiver and queues, synchronized channel-major blocks, online DSP, continuity monitoring, display reduction, native C ABI, simulator and offline numerical kernels.
- Python: existing logger integration (separate private repository until authorized), configuration, live plots, trigger commands/status, alarms, report/export, test harness. Python is not responsible for sample timing or per-sample loops.
- Communication: qualify existing nwstreams client first using read_raw; then a compatible native Rust receiver. The protocol is unofficial; keep supported LabVIEW receiver bridge as a fallback. Do not claim supported NI compatibility without hardware testing.
- Block contract: run/configuration revision, monotonic first sample index, UTC start reference and hardware sample period, channel IDs/order, sample count, calibrated units, quality flags, trigger sample index. Float32 channel-major transport, Float64 computation. Explicit length, endianness and ownership at ABI boundaries. No JSON waveform payloads.
- Independent controller recorder must not be blocked by any workstation or DSP queue. Detect gaps, reject invalid blocks, expose backpressure and stale results. Stop/arm policy is controller-owned. Active/standby workstation control requires explicit ownership.

## Throughput target

128 channels at 102400 samples/s/ch = 52.4288 MB/s of Float32 data (31.45728 GB for 600 seconds). Expansion to 160 channels = 65.536 MB/s (39.3216 GB for 600 seconds). Proposed 50 ms blocks: 5120 samples/channel, 2.62144 MB at 128 channels, 3.2768 MB at 160. Transport overhead, copies and disk metadata are additional. Windows workstation processing is soft real-time; no hard deadline guarantee. Full-rate acquisition, trigger and lossless recording are independently qualified. DSP latency targets depend on FFT size, overlap, selected channels and enabled analysis modes.

## Ordered development gates

| Phase | Deliverable | Required automated acceptance gate |
|---|---|---|
| 01 | Core bounded async waveform ingestion, sample continuity, all-channel statistics, selected-channel FFT/PSD, ABI v1 | Rust regression tests; Windows x64 DLL; historical CI run 1 passed |
| 02 | Parallel multichannel streaming FFT/PSD, configurable FFT length, overlap, linear/exponential/peak averaging, windows, versioned ABI | Python loads release Windows DLL; compare to NumPy FFT/PSD; test 128/160 channels, cross-block windows, gaps, averaging and invalid parameters. Initial run 2 failed at compilation; corrected run 3 passed. Kaiser window added with phase 3 and verified in run 4. |
| 03 | Complex CSD, H1/H2 FRF where valid, coherence, phase, real/imag spectrum, auto/cross correlation | Known gain/delay/phase, correlated and independent noise, denominator-zero behavior, NumPy/SciPy reference, reference selection and gap reset |
| 04 | Swept sine tracking: reference frequency, fundamental amplitude/phase, broadband RMS, fixed Hz or proportional tracking bandwidth, transmissibility, multi-run concatenate | Synthetic up/down sweeps with gain, phase, harmonics, noise and reference loss; report tracking accuracy and latency |
| 05 | Transient and SRS: trigger-event ingestion, positive/negative/primary/residual/maximax, damping and octave frequency grid, baseline correction | Analytic/reference shock waveforms, damping/frequency range checks, time-step convergence; preliminary vs final SRS distinguished |
| 06 | Band RMS and fractional octave 1/1 through 1/24; spectral range integration | Known tones/noise, compare power conservation and band boundaries; document standard/algorithm and limitations |
| 07 | Butterworth and Bessel low/high/band-pass/stop; persistent filter state and cutoff validation | SciPy reference, impulse/step/frequency response, phase, continuity between blocks, stability near limits |
| 08 | Integration/differentiation, complex/real arithmetic, polynomial fitting, smoothing, spike handling and data editing kernels | Analytical vectors, units, DC/edge handling, SciPy/NumPy reference; offline edits never mutate archived raw data |
| 09 | Peak picking, waterfall history, min/max envelope, plot-ready statistics | Known peaks, display reduction preserves extrema, bounded history, cursor/time alignment; latest results not lossless record |
| 10 | Network Streams integration: qualify Python read_raw adapter then native Rust transport with existing public fixture tests; fallback NI bridge | Replay fixtures, framing/multiple elements/credits, bounded sizes, partial frames, reconnect, discontinuity; real LabVIEW compatibility separately required |
| 11 | Real-time simulator for 128/160 channels, configurable signals, event/trigger simulation and fault injection | Deterministic samples, pacing, sample index, known gain/phase, gap/NaN/queue pressure, trigger timestamps |
| 12 | 600-second paced full-rate and extended endurance tests (24 h target) | Report accepted/processed blocks, drops, queue depth, p50/p95/p99/max latency, CPU/RSS, sustained rates, configuration and environment. Fail on loss in qualified mode. Never equate synthetic tests with hardware FAT. |
| 13 | Python ctypes wrapper, live demo and LabVIEW Call Library Function Node integration docs/examples; Windows distribution | Python tests against built DLL, ABI sizes/alignment, lifetime, invalid inputs, repeat create/destroy, API version, install and smoke. LabVIEW hardware execution separately verified. |
| 14 | Production qualification and release | Numerical accuracy matrix, requirements traceability, review/security, instrument front-end DSP allocation, real hardware sync/phase, trigger, recording/recovery, redundancy and network disconnect, FAT/SAT, offline installer/licensing. No production-ready claim until verified. |

Each phase is implemented on its own branch, built, tested, reviewed and recorded separately before the next phase. Merge only after Windows DLL and Python regression CI passes on the exact branch head. If CI fails, diagnose logs, fix and rerun. Do not mark a phase passed until the workflow and its numerical tests have succeeded. If hardware is unavailable, label the corresponding tests NOT RUN / pending.

## Required GitHub Actions pipeline

1. Checkout exact commit and build with Rust stable on Windows x64 only (user direction; no Linux build target).
2. Run Rust regression and negative tests in release mode.
3. Build cdylib (Windows x64 vibration_engine.dll).
4. Install Python and independent numerical reference dependencies (NumPy/SciPy as needed).
5. Load the actual compiled library via ctypes, declare argument and result types explicitly, submit real arrays and assert outputs against independent references. No mock DLLs or self-derived expected results.
6. Test malformed parameters, lifecycle, gap handling and pressure. Add numerical test cases with each feature. Fail on assertion, timeout or missing artifact.
7. Upload versioned library, C headers, Python test/wrapper and test reports; save workflow run ID, commit SHA, platform, result and outstanding limitations.
8. Add separate configurable duration performance/soak workflow; include paced 600-second run and manually dispatched 24-hour run. Publish measurements, not only a pass label.

## Implementation and qualification status

- Phase 01: CI run 1 (48510943141), commit f03f1db747b81d4fee058df98ba8f41231095ee0; Windows and Linux both passed five Rust tests; artifacts produced. Actual hardware not tested.
- Phase 02: implementation committed cd846d81138f4b9e93c36fef18ca7a6451b05d64; CI run 2 (48513270124) failed on a Rust match-arm syntax error. Fixed by commit 67813a7fa65e7bbd2baef7d8b1b509fa7903c0e2; run 3 (48514318783) passed 5 Rust and 3 Python tests on each historical platform.
- Phase 03: reference-channel CSD, H1/H2 FRF, coherence, phase, complex spectrum and circular correlations implemented; Kaiser window added. Windows-only CI run 4 (48516059059), commit 72ab0e7ae10a109021801b5dee5708d48f485f95: 5 Rust tests and 6 Python DLL tests passed, DLL artifact 16390800354. Synthetic numerical validation only; hardware and performance pending.
- Phase 04: swept sine streaming estimator merged in PR #1 (merge 24d8940075eecda430e1f48523157fc49e450d5c). Branch and PR Windows runs 7 (48517874583) and 8 (48517909371) passed 5 Rust and 9 Python DLL tests; DLL artifact 16391327692. Nominal bandwidth, gain, phase, up/down sweeps and reference loss tested. Multi-run persistence/plot concatenation, offline GUI controls, sustained performance and hardware remain pending. See rust/docs/SWEPT_SINE.md.
- Phase 05: streaming SRS merged in PR #2 (merge de5e16290e49d26689f77cdc1dd7d09ecfb34094). Windows branch and PR runs 12 (48519130538) and 13 (48519161327) passed 7 Rust and 13 Python DLL tests; artifact 16391419351. SciPy matrix-exponential comparison, event metadata, baseline subtraction, damping, octave grid, primary and residual peaks verified synthetically. Detrend/filtering, reference/tolerance plots, actual hardware trigger, instrument correlation and sustained full-channel latency remain pending. See rust/docs/SHOCK_SRS.md.
- Phase 06: fractional octave grid and band RMS merged in PR #3 (45cc7fbbc3292ec4bdd403533cce70de0a28a0b2); Windows runs 17 (48521093865) and 18 (48521145769) passed 9 Rust and 17 Python DLL tests; artifact 16392112456. Verified spacing, arbitrary band power, Nyquist coverage and 128-channel synthetic PSD against NumPy. FFT-based integration is not an IEC-certified filter bank; hardware and sustained latency pending. See rust/docs/OCTAVE_BANDS.md.
- Phase 07: Butterworth and magnitude-normalized Bessel streaming filters merged in PR #4 (e99661184b8b2bc21f56106aadbbed5f2570e8b2); Windows runs 22 (48523438549) and 23 (48523466615) passed 11 Rust and 21 Python DLL tests; artifact 16393956029. Complex frequency response and block continuity verified against SciPy, including 160-channel synthetic block. Hardware, sustained latency and offline zero-phase filtering remain pending. See rust/docs/DIGITAL_FILTERS.md.
- Phase 08: mathematical signal processing merged in PR #5 (9588d3271ff5119e52d48f59ebc2ba8df390c832); Windows runs 27 (48525740450) and 28 (48525768373) passed 13 Rust and 26 Python DLL tests; artifact 16395920699. Calculus, complex/real arithmetic, polynomial detrend, smoothing, spike removal and non-destructive editing validated against NumPy/SciPy. Unit/provenance metadata, offline GUI, long-duration drift and hardware performance remain pending. See rust/docs/MATH_ENGINE.md.
- Phase 09: waveform envelope, peaks, cursor and waterfall merged in PR #6 (6134f0e6c6171931a3845ecedf3675c45c9b7608); Windows runs 32 (48527674312) and 33 (48527700197) passed 15 Rust and 29 Python DLL tests; artifacts 16396007510 and 16395922493. GUI, hardware and sustained full-rate performance NOT RUN. See rust/docs/DISPLAY.md.
- Phase 10: experimental native single-reader Network Streams and Python raw adapter merged in PR #7 (2be6ec516053c1e1b87a8d5660020a311b63669a). Initial runs 37/38 failed because DBL fixture also contained command frames; corrected capture link selection. Windows runs 39 (48530084259) and 40 (48530095925) passed 15 Rust and 32 Python DLL tests; artifact 16398053563. Actual DBL public capture decode and synthetic handshake/fragmentation/multi-element credits/malformed input verified. Live LabVIEW/SGL endpoint, controller metadata, automatic reconnect, locator, multiplexed command/status, real full-rate throughput and redundancy NOT RUN or not implemented. See rust/docs/NETWORK_STREAMS.md.
- Phase 11: deterministic simulator merged in PR #8 (5276d9e9de8189a9c2f8ab1567b29dbcecae9723). Initial run 44 had a Rust literal syntax error, corrected before PR. Windows runs 45 (48530804231) and 46 (48530813231) passed 17 Rust and 35 Python DLL tests; artifact 16399126309. 128/160-channel analytical signal/FFT results, simulated triggers, gap and NaN injection verified. Sustained pacing, physical acquisition and real triggers NOT RUN. See rust/docs/SIMULATOR.md.
- Phase 12: paced synthetic benchmark software and short CI smoke merged in PR #9 (2c91eba551353645d5dbb785b6ddb17c932237ac); Windows runs 50 (48531607403) and 51 (48531636361) passed 17 Rust and 37 Python DLL tests; artifact 16400420096. Two-second selected-channel FFT/all-channel statistics smoke: 128 channels 52.419 MB/s, 160 channels 65.508 MB/s, no queue-full rejects, max poll-observed latency 5.515/5.743 ms respectively on run 50. This is not all-channel FFT or hardware qualification. 600-second all-channel FFT synthetic qualification passed on branch commit b6a2fd0a7be356745c9a0f4ed57966cc220654c2, run 48532210326: 128/160 channels 52.4287/65.5359 MB/s, 12000 accepted/processed blocks each, zero full rejects and missing samples, p99 poll-observed latency <=9 ms each, max 12.919/23.452 ms, sampled peak RSS 62.788/69.087 MB. FFT 2048, nonoverlap, 50 ms blocks, no network or recording. Artifacts 16400591976 and 16401130380. This benchmark used Phase 12 baseline, not the final candidate binary; re-run final candidate on target PC. 24-hour local run NOT RUN; see rust/docs/ENDURANCE.md.
- Phase 13: Windows Python bindings, headless simulator demo and portable SDK merged in PR #10 (feee42bf05c75be77c34d6c984d09b30fe99b490); Windows runs 57 (48532591658) and 58 (48532622825) passed 17 Rust and 39 Python DLL tests; artifact 16398687475. ABI layouts, lifecycle, cross-spectra, package manifest and 128-channel headless demo passed. Actual LabVIEW, Tk GUI visual acceptance, private logger integration NOT RUN. See rust/docs/LABVIEW_INTEGRATION.md.
- Phase 14: Windows software release candidate 0.2.0-rc.1 (ABI 1) merged in PR #11 (8419c704f26966bcfe3bb2cf3b3f0bdd4ee864b6); Windows runs 62 (48533556999) and 63 (48533599100) passed 17 Rust and 42 Python DLL tests, native C ABI compile and DLL smoke, 62 declared exports, extracted package smoke and tamper detection, dependency inventory; artifact 16401130055. Requirements traceability, security limitations and FAT/SAT procedure: rust/docs/QUALIFICATION.md. Actual LabVIEW/PXI, physical hardware, GUI visual acceptance and 24-hour run NOT RUN. Software candidate only; production sign-off blocked.
- No actual PXI, LabVIEW or network stream high-rate validation has been completed. Dedicated front-end DSP, cross-chassis clock/phase, sample recovery and redundancy must be verified on the final instrumentation. Existing private logger code remains outside this public repository.

## Release conventions

Versioned C ABI; additive exports rather than silently changing existing signatures. Publish the Windows x64 DLL with headers and Python test scripts from passing CI. Use an explicit configuration ID and version, fixed-width C types and clear memory ownership. Record dependencies and lockfile for reproducibility; preserve source and algorithm references. Never report build success based only on a commit or an uncompleted workflow.

## Follow-on workstation GUI — TCP simulation
Separate Windows TCP simulator and live PySide6 dashboard on feature/python-live-dashboard. VIB1 binary protocol with CRC and continuity checks, real DLL FFT/PSD and statistics, simulated trigger events, channel selector, plotting and CSV snapshots. Windows runs 67 (48535130047) and 68 (48535162768) passed 17 Rust and 45 Python tests including TCP and Qt; PR #12 merged. Native LabVIEW Network Streams and PXI/24h hardware qualification remain NOT RUN; see rust/docs/TCP_DASHBOARD.md.

## Workstation UI/UX increment
Separate branch feature/das-workstation-ui: dedicated navigation, persistent connection controls, live waveform/FFT overlay, actual DLL PSD/FRF, sine and selected-channel post-trigger SRS workspaces, channel calibration CSV and diagnostics. Windows CI pending. See rust/docs/WORKSTATION_UI.md for limitations and remaining requirements.

UI review revision: startup legend crash reproduced in runs 71/72; fix, top-tab visual design, dark/light, spectrum controls, multichannel selection/grid and real screenshot regression committed on same feature branch; Windows CI pending.

Desktop menu, graph properties and layout JSON added on same branch; duplicate legacy method definitions removed. Windows CI pending.

UI compact-layout follow-up on feature/das-workstation-ui: previous commit 274a44b passed Windows runs 79/80; reset grid stretches, compact toolbar, resizable channel readings panel and geometry regression. New CI pending; no hardware test claim.

## Part 1 — acquisition setup review branch
Base 804548a (feature/das-workstation-ui), branch feature/part-01-acquisition. Channel enable for short event capture, sensitivity conversion, spreadsheet save/recall/copy/print, all-channel verification, workstation triggers. Existing analysis pages retained. See rust/docs/PART1_ACQUISITION.md. Windows test results pending; do not merge. Parts 2–7 not started.

Part 1 correction: continuous disk streaming restored as feature, default 600 s, configurable to 86400 s; short functional CI only. User to run long-duration recording qualification. No merge; Parts 2–7 not started.

Part 2 display increment: live waterfall, snapshot review, manual and range-based automatic peak marks, PDF/printer and Word image + full numeric companion CSV reports. Existing graph properties/overlay/grid retained. Embedded interactive Word cursor and complete multi-run/batch channel UI not yet verified. CI pending.

Part 3 increment: read-only capture range access including interrupted files, run overlay and individual plots, UFF 58/58B via pyuff, CSV/ASCII/MAT/NPZ selected range export, reference check disables failed capture channel. Real NI front-end calibration/module isolation and physical crash/power recovery not qualified; independent UFF vendor interoperability pending. CI pending.

Part 4 increment: recorded-run offline tracked sine using native DLL, selectable reduced sample rate and low-pass, filtered/broadband/phase/transmissibility output, multi-run concatenation, processed export and live tracked-window CSV. Live history is still bounded display snapshots; full lossless per-window processed recording and actual swept simulator/source qualification remain pending. CI pending.

Part 5 increment: offline native FFT/PSD/CSD/FRF/coherence/phase/circular correlation/real-imaginary, octave RMS, integral/derivative, Nyquist plots and export/report through offline review; selectable reduced offline rate, window, averages, overlap and spectral line count. Live mode retains current FFT/PSD/FRF UI; other live products and hardware sample rate control not qualified. CI pending.

Part 6 increment: offline transient waveform, causal low/band-pass, DC/detrend, native SRS all 9 components and tolerance CSV overlays, processed export and plot reports. Workstation recording trigger forwarded to live selected-channel SRS. Live preprocessing/multichannel SRS and physical trigger not qualified. CI pending.

Part 7 increment: offline non-destructive real/complex operations, calculus, trig/hyperbolic, smoothing, polynomial, spike removal, signal edits and causal filters, explicit trusted executable NPZ adapter, derived-data re-analysis. MATLAB/C/C++/Java adapter implementations and end-user integration not validated; GUI complex input and live processing are limited. CI pending. No merge; long-duration and hardware qualification remain with user.

Integration corrections: Python 3.12-compatible pyuff pinned at 2.5.8 (newer versions unavailable in Windows CI), Qt disconnect test waits for the queued GUI state, recording arm status race removed; offline controls grouped into tabs. Final regression pending.

Display/report follow-up: batch FFT/time snapshots for all checked live channels (not just visible grid page), all-plot peak picking, tiled recorded/run review, selected/all Word reports with local full-resolution cursor HTML companion, and PDF embedded plot resource fix. Cursor inside Word itself still not implemented. CI pending.

Live-mode follow-up: source simulator rate selection 25.6/51.2/102.4/204.8 kS/s, random product selector, and tracked sine response CSV alongside active raw recording. No NI rate control, lossless hardware throughput or live shock preprocessing claim. Windows tests pending.

Live transient follow-up: selectable SRS components, tolerance overlays, optional post-event preprocessing (LP/BP/DC/trend; final SRS after event), duration up to 60s. Peak hold supports live amplitude/PSD without cross estimates; FFT entry validated. UFF required axis metadata corrected, independent new suites run after earlier test failures without suppressing the failing status. New Windows tests pending.

Part 3 software diagnostics follow-up: last-block signal/clipping/flatline/nonfinite checks, explicit operator-defined group capture isolation, setup file flush before raw recording, uncheckpointed row count and short abrupt-process-exit recovery test. Physical module isolation, NI self-test/calibration and sudden electrical power-off remain unverified.

UFF 58B fix: pyUFF 2.5.8 binary overwrite path truncates its own output. Write using append mode in a new temporary file, validate read-back of datasets and numeric values, then atomically replace destination. Windows roundtrip regression pending.

Offline review fixes requested on e63d088: dedicated math cutoff controls and complex processed-series math, RMS/min/max per frequency bin plus band RMS, recorded waterfall PDF, batch swept sine PDF/print, cursor and offline-only plot selection. New Windows regression pending. No merge or endurance run.

Review regression follow-up: wait for enabled Manual Trigger UI in Part 1 test (Run 99 had an ARMED/status-control timing race). Recorded waterfall includes calibrated dB legend and tiled image support; processed series remain available across analyses, including previous complex results. Final Windows CI pending.

4.1.12.11 recorded batch follow-up (base 47f2855; Run #102 SUCCESS): Recorded runs and Offline analysis share a batch time+FFT dialog. Select a recorded run, all/any captured channels, interval or entire run, source-rate FFT settings, frequency/amplitude peak limits, then generate one PDF or print job. Native DLL processes bounded channel blocks, plots calibrated time and FFT, lists every qualifying peak with continuation pages. PDF is atomic; print dialog supported, physical printer NOT RUN. No endurance run. New Windows regression pending; no merge.

TDMS/reliable acquisition follow-up: npTDMS channel segments in engineering units, per-channel properties and committed sample/byte checkpoints; legacy raw capture retained. PDF tests use QBuffer and explicitly unlink reports on Windows. Further transport/GUI integration and tests pending. No merge.

Independent network, recorder and DSP path: bounded 8-frame raw queue; only analysis queue may skip (explicit diagnostic). Reliable VIB1 TCP opt-in with cumulative ACK after writer checkpoint, retained pending frame and reconnect replay. Simulator modes fixed/swept/random/shock. TDMS default in GUI, raw still selectable. Physical Network Streams sender adapter and endurance not qualified. Tests pending.

Added all-channel optional live SRS, TDMS prefix recovery, reliable TCP and slow-disk/slow-DSP/forced-disconnect sample comparison tests. Protocol documented in rust/docs/RELIABLE_RECORDING.md. Real NI Network Streams receiver and process-restart resume NOT qualified. Windows CI pending; no merge.

Run #105 passed the PDF lock fix (full Windows suite). TDMS failed-segment recovery preserves the last committed prefix; injected partial segment test added. Latest full verification pending.

Experimental Network Streams source selection via optional nwstreams package: strict one-frame String element, reverse reliable ACK/HELLO, same independent pipeline. Stand-in endpoint replay regression compares every sample. Actual LabVIEW/NI Network Streams NOT RUN. Added explicit first/replay response index validation. No merge.

Run #107: 128-channel fixed, swept sine, random tests passed; both slow-disk/slow-DSP disconnect tests matched every one of 10,485,760 samples each. All-channel SRS failed because the read capacity still counted only one channel; corrected to len(output). Simulator adds eight-block source spool and reports queue/backpressure. New regression and latest Windows CI pending; no merge.

Recording fault-path hardening: a final flush/checkpoint failure reports FAULT, not COMPLETE; stop waits for receiver/writer shutdown; full TCP CRC/sequence error regression verifies no ACK for faulty frame and preservation of committed prefix. Windows tests pending; no merge.

Network Streams stand-in test follow-up (Run #109 ARMED timeout): pace synthetic endpoint, explicitly wait for arm acknowledgement before fire, inject disconnect during active capture, compare exact samples from recorded first index and cumulative ACKs. Diagnostic context added to failures. Actual NI endpoints remain NOT RUN.

Review 793e646: Run 112 Network Streams test timed out with received=2/writer=1, no transport error. Eager TDMS import before worker launch; deterministic stand-in contract tests use actual Pipeline, strict ACK gates and three disconnect locations without Qt/DSP scheduling dependence. Real 128-channel Qt/DSP regressions retained. UTC/local capture start timestamps added to event.json (workstation clock, not hardware timestamp). Windows verification pending.

Review follow-up: user identified Qt QTest.qWait GIL starvation (Linux 8/8 with processEvents + sleep) and repeated TDMS parsing bottleneck (user measurement 401ms to 0.4ms/read). Shared wait helper now pumps Qt and sleeps in Python; deterministic transport test retained. Single persistent lazy TdmsFile reader per Run, closed before recovery cleanup. Offline selection no longer silently truncates: chunks up to 2M, explicit 8M total sample-value cap; batch report streams full range and uses native whole-selection peak hold independent of averaging, includes end-aligned tail. Added 30s burst regression, metadata open-count check, explicit range and sine/SRS validation regressions. Windows CI pending, no merge or hardware/endurance claim.

Run #126 verified Network Streams regression but exposed persistent TDMS handle leak in slow disk/DSP test and queued online signal race in GUI regression. Run now supports explicit context management, close on failed open, idempotent close; recorded/offline dialogs close their owned Runs on close/reject and main-window shutdown. Tests close readers before temp directory deletion, verify rename after dialog exit, and wait for online state before rendering. Independent tests, packaging and qualification run after prior test failures if build/syntax passed; any failing step still fails the job. No merge. Latest Windows CI pending.

4.1.12.12 review: native OOXML XY scatter charts with embedded XLSX workbook, picked/active tracking and visible snapshot Graph Properties cursor markers plus numeric tables. Word charts are static editable snapshots, not LabVIEW-style moving cursors. Long series have explicit min/max envelope (20k per series/200k total); full CSV remains; waterfall exports editable selected spectral slices with explicit limitation, full slice CSV. Recorded and Offline review Length no longer limited to 30s; Entire run uses exact sample count, preserves 8M-value memory error, streaming report inherits full-run selection. Regression tests inspect chart XML/workbook, markers, no image, full-run selection and memory warning. Desktop Microsoft Word rendering/editing and hardware/endurance NOT RUN. Windows CI pending; no merge.
