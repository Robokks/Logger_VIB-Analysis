//! Streaming channel-major f32 acquisition; selected-channel FFT and PSD.
//! The acquisition/recording layer is independent. No network or NI driver here.
use std::collections::VecDeque;
use std::f64::consts::PI;
use std::sync::{Arc, Mutex, mpsc::{self, SyncSender, TrySendError}};
use std::thread::{self, JoinHandle};

pub const OK: i32 = 0;
pub const INVALID: i32 = -1;
pub const FULL: i32 = -2;
pub const CLOSED: i32 = -3;
pub const NOT_READY: i32 = -4;
pub const INTERNAL: i32 = -5;

#[derive(Clone, Copy, Debug)]
pub struct Config {
    pub channels: usize,
    pub sample_rate: f64,
    pub fft_len: usize,
    pub max_block_samples: usize,
    pub queue_depth: usize,
    pub analysis_channel: usize,
    pub hann: bool,
}

impl Config {
    pub fn valid(&self) -> bool {
        self.channels > 0 && self.channels <= 160
            && self.sample_rate.is_finite() && self.sample_rate > 0.0
            && self.sample_rate <= 1_000_000.0
            && self.fft_len >= 8 && self.fft_len <= 65536 && self.fft_len.is_power_of_two()
            && self.max_block_samples > 0 && self.max_block_samples <= 65536
            && self.queue_depth > 0 && self.queue_depth <= 128
            && self.analysis_channel < self.channels
            && self.channels.checked_mul(self.max_block_samples)
                .and_then(|v| v.checked_mul(self.queue_depth + 2))
                .and_then(|v| v.checked_mul(4))
                .is_some_and(|v| v <= 512 * 1024 * 1024)
    }
}

#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct Statistics {
    pub mean: f64,
    pub rms: f64,
    pub minimum: f64,
    pub maximum: f64,
    pub peak: f64,
}

fn statistics(x: &[f32]) -> Statistics {
    let mut sum = 0.0;
    let mut ss = 0.0;
    let mut min = f64::INFINITY;
    let mut max = f64::NEG_INFINITY;
    for &v in x {
        let v = f64::from(v);
        sum += v;
        ss += v * v;
        min = min.min(v);
        max = max.max(v);
    }
    Statistics { mean: sum / x.len() as f64, rms: (ss / x.len() as f64).sqrt(),
        minimum: min, maximum: max, peak: min.abs().max(max.abs()) }
}

#[derive(Debug, Clone)]
pub struct Spectrum {
    pub frequency: Vec<f64>,
    pub amplitude: Vec<f64>,
    pub psd: Vec<f64>,
}

/// One-sided peak amplitude and density; periodic Hann or rectangular window.
/// DC and Nyquist are not doubled. PSD is in input units squared / Hz.
pub fn spectrum(x: &[f32], fs: f64, hann: bool) -> Option<Spectrum> {
    let n = x.len();
    if n < 8 || n > 65536 || !n.is_power_of_two() || !fs.is_finite()
        || fs <= 0.0 || x.iter().any(|v| !v.is_finite()) { return None; }
    let mut re = vec![0.0; n];
    let mut im = vec![0.0; n];
    let (mut sw, mut sw2) = (0.0, 0.0);
    let bits = n.trailing_zeros();
    for (i, &v) in x.iter().enumerate() {
        let w = if hann { 0.5 - 0.5 * (2.0 * PI * i as f64 / n as f64).cos() } else { 1.0 };
        sw += w;
        sw2 += w * w;
        re[i.reverse_bits() >> (usize::BITS - bits)] = f64::from(v) * w;
    }
    let mut len = 2;
    while len <= n {
        let half = len / 2;
        let angle = -2.0 * PI / len as f64;
        for j in 0..half {
            let (s, c) = (angle * j as f64).sin_cos();
            for k in (j..n).step_by(len) {
                let l = k + half;
                let tr = c * re[l] - s * im[l];
                let ti = s * re[l] + c * im[l];
                re[l] = re[k] - tr;
                im[l] = im[k] - ti;
                re[k] += tr;
                im[k] += ti;
            }
        }
        len *= 2;
    }
    let mut out = Spectrum { frequency: Vec::with_capacity(n/2+1),
        amplitude: Vec::with_capacity(n/2+1), psd: Vec::with_capacity(n/2+1) };
    for k in 0..=n/2 {
        let power = re[k]*re[k] + im[k]*im[k];
        let factor = if k == 0 || k == n/2 { 1.0 } else { 2.0 };
        out.frequency.push(k as f64 * fs / n as f64);
        out.amplitude.push(factor * power.sqrt() / sw);
        out.psd.push(factor * power / (fs * sw2));
    }
    Some(out)
}

#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct Info {
    pub first_sample: u64,
    pub next_sample: u64,
    pub processed_blocks: u64,
    pub missing_samples: u64,
    pub discontinuities: u64,
    pub invalid_blocks: u64,
    pub spectrum_valid: u32,
    pub reserved: u32,
}

#[derive(Clone, Debug, Default)]
pub struct Snapshot {
    pub info: Info,
    pub statistics: Vec<Statistics>,
    pub spectrum: Option<Spectrum>,
}

struct Block { first: u64, samples: usize, data: Vec<f32> }

struct Processor {
    cfg: Config,
    history: VecDeque<f32>,
    expected: Option<u64>,
    result: Snapshot,
}

impl Processor {
    fn new(cfg: Config) -> Self {
        Self { cfg, history: VecDeque::with_capacity(cfg.fft_len), expected: None,
            result: Snapshot::default() }
    }
    fn process(&mut self, b: Block) {
        if b.data.iter().any(|v| !v.is_finite())
            || self.expected.is_some_and(|e| b.first < e) {
            self.result.info.invalid_blocks = self.result.info.invalid_blocks.saturating_add(1);
            return;
        }
        if let Some(e) = self.expected {
            if b.first != e {
                self.result.info.discontinuities = self.result.info.discontinuities.saturating_add(1);
                self.result.info.missing_samples = self.result.info.missing_samples.saturating_add(b.first - e);
                self.history.clear();
            }
        }
        let next = b.first + b.samples as u64; // checked before submission
        self.expected = Some(next);
        self.result.info.first_sample = b.first;
        self.result.info.next_sample = next;
        self.result.info.processed_blocks = self.result.info.processed_blocks.saturating_add(1);
        self.result.statistics = b.data.chunks_exact(b.samples).map(statistics).collect();
        let start = self.cfg.analysis_channel * b.samples;
        let selected = &b.data[start..start+b.samples];
        if selected.len() >= self.cfg.fft_len {
            self.history.clear();
            self.history.extend(&selected[selected.len()-self.cfg.fft_len..]);
        } else {
            let discard = (self.history.len() + selected.len()).saturating_sub(self.cfg.fft_len);
            self.history.drain(..discard);
            self.history.extend(selected);
        }
        self.result.spectrum = if self.history.len() == self.cfg.fft_len {
            spectrum(self.history.make_contiguous(), self.cfg.sample_rate, self.cfg.hann)
        } else { None };
        self.result.info.spectrum_valid = u32::from(self.result.spectrum.is_some());
    }
}

/// One background analysis worker; bounded block queue; latest results only.
/// The caller must independently retain every raw block for recording.
pub struct Engine {
    cfg: Config,
    tx: Option<SyncSender<Block>>,
    latest: Arc<Mutex<Snapshot>>,
    worker: Option<JoinHandle<()>>,
}

impl Engine {
    pub fn new(cfg: Config) -> Option<Self> {
        if !cfg.valid() { return None; }
        let (tx, rx) = mpsc::sync_channel::<Block>(cfg.queue_depth);
        let latest = Arc::new(Mutex::new(Snapshot::default()));
        let shared = Arc::clone(&latest);
        let worker = thread::Builder::new().name("vibration-dsp".into()).spawn(move || {
            let mut proc = Processor::new(cfg);
            while let Ok(block) = rx.recv() {
                proc.process(block);
                match shared.lock() {
                    Ok(mut snapshot) => *snapshot = proc.result.clone(),
                    Err(_) => break,
                }
            }
        }).ok()?;
        Some(Self { cfg, tx: Some(tx), latest, worker: Some(worker) })
    }
    pub fn submit(&self, first: u64, samples: usize, data: &[f32]) -> i32 {
        if samples == 0 || samples > self.cfg.max_block_samples
            || self.cfg.channels.checked_mul(samples) != Some(data.len())
            || first.checked_add(samples as u64).is_none() { return INVALID; }
        let Some(tx) = self.tx.as_ref() else { return CLOSED; };
        match tx.try_send(Block { first, samples, data: data.to_vec() }) {
            Ok(()) => OK,
            Err(TrySendError::Full(_)) => FULL,
            Err(TrySendError::Disconnected(_)) => CLOSED,
        }
    }
    pub fn snapshot(&self) -> Result<Snapshot, i32> {
        self.latest.lock().map(|v| v.clone()).map_err(|_| INTERNAL)
    }
}

impl Drop for Engine {
    fn drop(&mut self) {
        self.tx.take();
        if let Some(w) = self.worker.take() { let _ = w.join(); }
    }
}

// C ABI v1. Pointers are caller-owned. See include/vibration_engine.h.
// Creation/destruction are not concurrent with operations on the same handle.
#[no_mangle]
pub extern "C" fn ve_abi_version() -> u32 { 1 }

#[no_mangle]
pub extern "C" fn ve_create(channels: u32, sample_rate: f64, fft_len: u32,
    max_block_samples: u32, queue_depth: u32, analysis_channel: u32, window: u32) -> *mut Engine {
    if window > 1 { return std::ptr::null_mut(); }
    let cfg = Config { channels: channels as usize, sample_rate, fft_len: fft_len as usize,
        max_block_samples: max_block_samples as usize, queue_depth: queue_depth as usize,
        analysis_channel: analysis_channel as usize, hann: window == 1 };
    Engine::new(cfg).map(|e| Box::into_raw(Box::new(e))).unwrap_or(std::ptr::null_mut())
}

/// # Safety
/// Handle must be live; data must point to len aligned readable f32 values.
#[no_mangle]
pub unsafe extern "C" fn ve_submit(handle: *const Engine, first: u64, samples: u32,
    data: *const f32, len: usize) -> i32 {
    let Some(e) = handle.as_ref() else { return INVALID; };
    if data.is_null() || samples == 0 || samples as usize > e.cfg.max_block_samples
        || e.cfg.channels.checked_mul(samples as usize) != Some(len) { return INVALID; }
    e.submit(first, samples as usize, std::slice::from_raw_parts(data, len))
}

/// # Safety
/// All pointers must be valid aligned and writable for the indicated capacities;
/// output arrays must not overlap. Handle must be live.
#[no_mangle]
pub unsafe extern "C" fn ve_read(handle: *const Engine, info: *mut Info,
    stats: *mut Statistics, stats_cap: usize, frequency: *mut f64,
    amplitude: *mut f64, psd: *mut f64, bins_cap: usize) -> i32 {
    let Some(e) = handle.as_ref() else { return INVALID; };
    if info.is_null() || stats.is_null() || frequency.is_null() || amplitude.is_null() || psd.is_null()
        || stats_cap < e.cfg.channels || bins_cap < e.cfg.fft_len / 2 + 1 { return INVALID; }
    let s = match e.snapshot() { Ok(s) => s, Err(code) => return code };
    info.write(s.info);
    if s.info.processed_blocks == 0 { return NOT_READY; }
    std::ptr::copy_nonoverlapping(s.statistics.as_ptr(), stats, s.statistics.len());
    if let Some(spec) = s.spectrum {
        let n = spec.frequency.len();
        std::ptr::copy_nonoverlapping(spec.frequency.as_ptr(), frequency, n);
        std::ptr::copy_nonoverlapping(spec.amplitude.as_ptr(), amplitude, n);
        std::ptr::copy_nonoverlapping(spec.psd.as_ptr(), psd, n);
    }
    OK
}

/// # Safety
/// Call exactly once for a live handle, after all other operations finish.
#[no_mangle]
pub unsafe extern "C" fn ve_destroy(handle: *mut Engine) {
    if !handle.is_null() { drop(Box::from_raw(handle)); }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn tone(n: usize, bin: usize, peak: f64) -> Vec<f32> {
        (0..n).map(|i| (peak * (2.0*PI*bin as f64*i as f64/n as f64).sin()) as f32).collect()
    }
    fn cfg() -> Config {
        Config { channels: 2, sample_rate: 102400.0, fft_len: 1024,
            max_block_samples: 5120, queue_depth: 4, analysis_channel: 1, hann: true }
    }
    fn block(first: u64, n: usize) -> Block {
        Block { first, samples: n, data: [vec![2.0; n], vec![3.0; n]].concat() }
    }
    #[test]
    fn coherent_tone_and_psd_integral() {
        let x = tone(1024, 17, 2.0);
        for hann in [false, true] {
            let s = spectrum(&x, 102400.0, hann).unwrap();
            assert!((s.frequency[17] - 1700.0).abs() < 1e-12);
            assert!((s.amplitude[17] - 2.0).abs() < 1e-6);
            assert!((s.psd.iter().sum::<f64>() * 100.0 - 2.0).abs() < 1e-6);
            assert!((statistics(&x).rms - 2.0f64.sqrt()).abs() < 1e-6);
        }
    }
    #[test]
    fn dc_nyquist_not_doubled() {
        let dc = spectrum(&vec![2.0; 1024], 102400.0, false).unwrap();
        assert!((dc.amplitude[0] - 2.0).abs() < 1e-12);
        let x: Vec<f32> = (0..1024).map(|i| if i%2==0 { 3.0 } else { -3.0 }).collect();
        let ny = spectrum(&x, 102400.0, false).unwrap();
        assert!((ny.amplitude[512] - 3.0).abs() < 1e-12);
    }
    #[test]
    fn streaming_history_and_gap() {
        let mut p = Processor::new(cfg());
        p.process(block(0, 512));
        assert!(p.result.spectrum.is_none());
        p.process(block(512, 512));
        assert_eq!(p.result.info.spectrum_valid, 1);
        assert_eq!(p.result.statistics[0].rms, 2.0);
        assert_eq!(p.result.statistics[1].rms, 3.0);
        assert!((p.result.spectrum.as_ref().unwrap().amplitude[0] - 3.0).abs() < 1e-8);
        p.process(block(2048, 512));
        assert_eq!(p.result.info.missing_samples, 1024);
        assert_eq!(p.result.info.discontinuities, 1);
        assert!(p.result.spectrum.is_none());
        p.process(block(1024, 512));
        assert_eq!(p.result.info.invalid_blocks, 1);
        assert_eq!(p.result.info.next_sample, 2560);
        let mut bad = block(2560, 512);
        bad.data[0] = f32::NAN;
        p.process(bad);
        assert_eq!(p.result.info.invalid_blocks, 2);
    }
    #[test]
    fn maximum_channel_block_and_ffi() {
        for channels in [128u32,160] {
            let n = 5120u32;
            let e = ve_create(channels, 102400.0, 1024, n, 4, channels-1, 0);
            assert!(!e.is_null());
            let mut data = vec![1.0f32; channels as usize*n as usize];
            data[(channels as usize-1)*n as usize..].fill(4.0);
            let mut info = Info::default();
            let mut stats = vec![Statistics::default(); channels as usize];
            let mut freq = vec![0.0;513]; let mut amp = freq.clone(); let mut psd = freq.clone();
            unsafe {
                assert_eq!(ve_submit(e,0,n,data.as_ptr(),data.len()-1), INVALID);
                assert_eq!(ve_submit(e,0,n,data.as_ptr(),data.len()), OK);
                let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
                loop {
                    let r = ve_read(e,&mut info,stats.as_mut_ptr(),stats.len(),
                        freq.as_mut_ptr(),amp.as_mut_ptr(),psd.as_mut_ptr(),freq.len());
                    if r == OK { break; }
                    assert_eq!(r, NOT_READY);
                    assert!(std::time::Instant::now() < deadline);
                    thread::sleep(std::time::Duration::from_millis(1));
                }
                assert_eq!(info.next_sample, n as u64);
                assert_eq!(stats[channels as usize-1].rms, 4.0);
                assert_eq!(info.spectrum_valid, 1);
                assert!((amp[0]-4.0).abs()<1e-9);
                ve_destroy(e);
            }
        }
    }
    #[test]
    fn bad_configuration_rejected() {
        let mut c=cfg(); c.queue_depth=0; assert!(Engine::new(c).is_none());
        c=cfg(); c.fft_len=1000; assert!(Engine::new(c).is_none());
        assert!(spectrum(&[0.0; 7], 1.0, false).is_none());
    }
}

// Versioned multichannel API, preserving the original selected-channel ABI.
pub mod multi;

pub mod sine;

pub mod shock;

pub mod octave;

pub mod filters;

pub mod math;

pub mod display;

pub mod network;

pub mod simulator;
