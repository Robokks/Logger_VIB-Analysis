"""Display-only Butterworth filter for the live graphs.

The filter never touches the recording, statistics or exports. Each displayed waveform block is filtered
forward and backward (zero phase), so the magnitude response is |H|² and the cutoff is the -6 dB point.
The FFT and PSD graphs apply the same response to the analysed spectrum, so waveform and spectrum agree.
"""
from dataclasses import dataclass
import numpy as np
from scipy import signal
from PySide6 import QtWidgets

KINDS = ("Off", "Low-pass", "High-pass", "Band-pass", "Band-stop")
_SHORT = {"Low-pass": "LP", "High-pass": "HP", "Band-pass": "BP", "Band-stop": "BS"}
MAX_ORDER = 8


@dataclass(frozen=True)
class Spec:
    kind: str = "Off"
    f1: float = 100.0   # cutoff for low/high-pass, lower edge for band filters
    f2: float = 2000.0  # upper edge for band filters
    order: int = 4
    channels: tuple = ()  # zero-based channel indices the filter applies to; empty = every channel

    def band(self):
        return self.kind in ("Band-pass", "Band-stop")

    def summary(self):
        if self.kind == "Off":
            return "Off"
        edges = f"{self.f1:g}–{self.f2:g} Hz" if self.band() else f"{self.f1:g} Hz"
        return f"{_SHORT[self.kind]} {edges}"

    def scope(self):
        """Short text for the channels the filter applies to."""
        if not self.channels:
            return "all channels"
        names = ", ".join(f"CH{i+1:03d}" for i in self.channels[:6])
        return names + (f" … ({len(self.channels)} channels)" if len(self.channels) > 6 else "")


def validate(spec, fs=None):
    if spec.kind not in KINDS:
        raise ValueError("Unknown filter type")
    if (not isinstance(spec.channels, tuple) or len(spec.channels) > 160 or len(set(spec.channels)) != len(spec.channels)
            or not all(type(c) is int and 0 <= c < 160 for c in spec.channels)):
        raise ValueError("Invalid channel list")
    if spec.kind == "Off":
        return spec
    if type(spec.order) is not int or not 1 <= spec.order <= MAX_ORDER:
        raise ValueError(f"Order must be 1 to {MAX_ORDER}")
    edges = (spec.f1, spec.f2) if spec.band() else (spec.f1,)
    if not all(np.isfinite(v) and v > 0 for v in edges):
        raise ValueError("Frequencies must be positive")
    if spec.band() and not spec.f1 < spec.f2:
        raise ValueError("The upper frequency must exceed the lower frequency")
    if fs is not None and max(edges) >= fs/2:
        raise ValueError(f"Frequencies must be below Nyquist ({fs/2:g} Hz)")
    return spec


def design(spec, fs):
    """Second-order sections, or None when off. Raises ValueError for unusable settings."""
    validate(spec, fs)
    if spec.kind == "Off":
        return None
    btype = {"Low-pass": "lowpass", "High-pass": "highpass", "Band-pass": "bandpass", "Band-stop": "bandstop"}[spec.kind]
    edges = [spec.f1, spec.f2] if spec.band() else spec.f1
    return signal.butter(spec.order, edges, btype=btype, fs=fs, output="sos")


def apply(sos, x):
    """Zero-phase filter along the last axis of one block. Blocks too short to pad are returned unchanged."""
    x = np.asarray(x)
    default = 3*(2*len(sos)+1-min(int((sos[:, 2] == 0).sum()), int((sos[:, 5] == 0).sum())))
    if x.shape[-1] < 8:
        return x
    y = signal.sosfiltfilt(sos, x.astype(np.float64), axis=-1, padlen=min(default, x.shape[-1]-1))
    return y.astype(np.float32 if x.dtype == np.float32 else np.float64)


def gain(sos, hz, fs):
    """Zero-phase magnitude response |H|² at the given frequencies."""
    _, h = signal.sosfreqz(sos, worN=np.asarray(hz, dtype=np.float64), fs=fs)
    return np.abs(h)**2


class FilterDialog(QtWidgets.QDialog):
    """Small modeless settings window; the owner supplies fs and receives the validated Spec."""
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle("Channel filter")
        self.setModal(False)
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        self.kind = QtWidgets.QComboBox()
        self.kind.addItems(KINDS)
        self.f1 = QtWidgets.QDoubleSpinBox()
        self.f2 = QtWidgets.QDoubleSpinBox()
        for box in (self.f1, self.f2):
            box.setRange(0.01, 500000)
            box.setDecimals(2)
            box.setSuffix(" Hz")
            box.setGroupSeparatorShown(True)
        self.order = QtWidgets.QSpinBox()
        self.order.setRange(1, MAX_ORDER)
        self.order.setToolTip("Butterworth order. The forward-backward filtering doubles the effective roll-off.")
        self.label1 = QtWidgets.QLabel("Cutoff")
        self.label2 = QtWidgets.QLabel("Upper edge")
        self.scope_box = QtWidgets.QComboBox()
        self.scope_box.addItems(("All channels", "Channels ticked in the list", "Focus channel only"))
        self.scope_box.setToolTip("Channels ticked in the list are fixed when you press Apply. Other channels stay unfiltered.")
        self.scope_now = QtWidgets.QLabel("")
        self.scope_now.setWordWrap(True)
        form.addRow("Type", self.kind)
        form.addRow(self.label1, self.f1)
        form.addRow(self.label2, self.f2)
        form.addRow("Order", self.order)
        form.addRow("Apply to", self.scope_box)
        form.addRow("Filtering now", self.scope_now)
        layout.addLayout(form)
        note = QtWidgets.QLabel("Applies to the chosen channels on the live time, FFT and PSD graphs. Display only: recordings, "
                                "RMS/Min/Max/Peak values and exports stay unfiltered. Zero-phase, so the cutoff is the "
                                "-6 dB point. Use cutoffs well above 1 / block length.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.status = QtWidgets.QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QtWidgets.QHBoxLayout()
        apply_btn = QtWidgets.QPushButton("Apply")
        off_btn = QtWidgets.QPushButton("Turn off")
        close_btn = QtWidgets.QPushButton("Close")
        for b in (apply_btn, off_btn, close_btn):
            row.addWidget(b)
        layout.addLayout(row)
        apply_btn.clicked.connect(self.apply)
        off_btn.clicked.connect(self.turn_off)
        close_btn.clicked.connect(self.close)
        self.kind.currentTextChanged.connect(self.sync)
        self.load(owner.filter_spec)

    def load(self, spec):
        self.kind.setCurrentText(spec.kind)
        self.f1.setValue(spec.f1)
        self.f2.setValue(spec.f2)
        self.order.setValue(spec.order)
        self.scope_box.setCurrentIndex(0)
        self.scope_now.setText("filter off" if spec.kind == "Off" else spec.scope())
        self.sync()

    def sync(self, *args):
        kind = self.kind.currentText()
        band = kind in ("Band-pass", "Band-stop")
        self.f1.setEnabled(kind != "Off")
        self.f2.setEnabled(band)
        self.order.setEnabled(kind != "Off")
        self.label1.setText("Lower edge" if band else "Cutoff")
        self.label2.setEnabled(band)

    def spec(self):
        channels = ()
        if self.scope_box.currentIndex() == 1:
            channels = tuple(int(i) for i in self.owner.selected())
        elif self.scope_box.currentIndex() == 2:
            channels = (max(0, int(self.owner.channel.currentIndex())),)
        return Spec(self.kind.currentText(), float(self.f1.value()), float(self.f2.value()), int(self.order.value()), channels)

    def apply(self):
        spec = self.spec()
        if spec.kind != "Off" and self.scope_box.currentIndex() == 1 and not spec.channels:
            self.status.setText("Tick at least one channel in the channel list first.")
            return
        try:
            validate(spec, self.owner.source_rate())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.status.setText("")
        self.owner.set_filter(spec)

    def turn_off(self):
        self.kind.setCurrentText("Off")
        self.apply()
