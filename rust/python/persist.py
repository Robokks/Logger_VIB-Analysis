"""Remember the last used settings between runs: connection, analysis and recording setup, channel setup, display layout.

Stored with QSettings (Windows registry, HKCU\\Software\\Dynaspede\\VibrationDAS) as one JSON text. Set VIB_SETTINGS_FILE to
use an .ini file instead (used by the tests). A damaged or unknown entry is skipped; it never stops the program from starting.
"""
import json
import os
from PySide6 import QtCore, QtWidgets

VERSION = 1
KEY = "workstation"
# (attribute of the dashboard, how its value is read and written)
FIELDS = (
    ("transport", "combo_text"), ("host", "text"), ("port", "value"), ("reliable", "check"),
    ("ns_port", "value"), ("ns_data", "text"), ("ns_ack", "text"), ("jki_local", "text"), ("jki_remote", "text"),
    ("jki_order", "combo_index"), ("jki_auto", "check"), ("jki_channels", "combo_index"), ("jki_rate", "value"),
    ("daq_channels", "text"), ("daq_rate", "value"), ("daq_block", "value"), ("daq_limit", "value"),
    ("analysis", "combo_text"), ("fft", "combo_text"), ("overlap", "value"), ("window", "combo_index"), ("avg", "value"),
    ("mode", "combo_index"), ("reference", "value"),
    ("sine_lo", "value"), ("sine_hi", "value"), ("sine_band", "value"), ("sine_band_mode", "combo_index"),
    ("damping", "value"), ("shock_lo", "value"), ("shock_hi", "value"), ("div", "combo_text"), ("duration", "value"),
    ("shock_lp", "value"), ("shock_hp", "value"), ("shock_dc", "check"), ("shock_trend", "check"), ("shock_all", "check"),
    ("event_folder", "text"), ("event_storage", "combo_text"), ("event_seconds", "value"), ("event_mode", "combo_text"),
    ("event_channel", "value"), ("event_threshold", "value"), ("stats_on", "check"), ("stats_interval", "value"),
)


def store():
    path = os.environ.get("VIB_SETTINGS_FILE")
    if path:
        return QtCore.QSettings(path, QtCore.QSettings.Format.IniFormat)
    return QtCore.QSettings("Dynaspede", "VibrationDAS")


def _read(widget, kind):
    if kind == "text":
        return widget.text()
    if kind == "value":
        return widget.value()
    if kind == "check":
        return widget.isChecked()
    if kind == "combo_text":
        return widget.currentText()
    return widget.currentIndex()


def _write(widget, kind, value):
    if kind == "text" and isinstance(value, str):
        widget.setText(value)
    elif kind == "value" and isinstance(value, (int, float)) and not isinstance(value, bool):
        widget.setValue(value)
    elif kind == "check" and isinstance(value, bool):
        widget.setChecked(value)
    elif kind == "combo_text" and isinstance(value, str):
        if widget.isEditable():
            widget.setCurrentText(value)
        elif widget.findText(value) >= 0:
            widget.setCurrentText(value)
    elif kind == "combo_index" and isinstance(value, int) and not isinstance(value, bool) and 0 <= value < widget.count():
        widget.setCurrentIndex(value)


def collect(win):
    data = {"version": VERSION, "setup": {}}
    for name, kind in FIELDS:
        widget = getattr(win, name, None)
        if widget is not None:
            data["setup"][name] = _read(widget, kind)
    try:
        data["channels"] = win.config.rows()
    except ValueError:
        pass   # a half-edited channel table is not worth saving
    data["layout"] = win.menus.layout()
    return data


def save(win):
    """Write the current settings; returns False (and leaves the old ones) on any problem."""
    try:
        settings = store()
        settings.setValue(KEY, json.dumps(collect(win), allow_nan=False))
        settings.sync()
        return True
    except (OSError, ValueError, TypeError):
        return False


def load(win):
    """Apply the saved settings to the dashboard; True when there were saved settings."""
    try:
        data = json.loads(str(store().value(KEY, "") or ""))
    except (ValueError, TypeError):
        return False
    if not isinstance(data, dict) or data.get("version") != VERSION:
        return False
    setup = data.get("setup")
    if isinstance(setup, dict):
        for name, kind in FIELDS:
            widget = getattr(win, name, None)
            if widget is not None and name in setup:
                try:
                    _write(widget, kind, setup[name])
                except (TypeError, ValueError):
                    pass
    channels = data.get("channels")
    if isinstance(channels, list):
        try:
            win.config.put(channels)
        except (ValueError, TypeError, IndexError):
            pass
    layout = data.get("layout")
    if isinstance(layout, dict):
        try:
            win.menus.apply_layout(layout)
        except (ValueError, TypeError, KeyError):
            pass
    return True
