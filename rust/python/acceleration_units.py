"""Display-only acceleration unit conversion after channel calibration."""
import math

G0 = 9.80665
OUTPUTS = ("Channel unit", "g RMS", "m/s² RMS", "dB re 1 µm/s²", "dB re 1 m/s²")
# Live graph units. 0 keeps the channel unit; 3 and 4 are decibel levels for spectra.
GRAPH_UNITS = ("Channel unit", "g", "m/s²", "dB re 1 m/s²", "dB re 1 µm/s²")
_DB_REFERENCE = {3: 1.0, 4: 1e-6}


def si_factor(unit, raw_unit="Unknown"):
    """Multiplier from the channel unit to m/s², or None if it is not an acceleration unit."""
    unit = unit.strip().lower().replace("²", "2").replace("^", "").replace(" ", "")
    if unit == "raw":
        unit = raw_unit.strip().lower().replace("²", "2").replace("^", "").replace(" ", "")
    if unit in ("g", "grms"):
        return G0
    if unit in ("m/s2", "m/s2rms"):
        return 1.0
    return None


def graph_scale(unit, raw_unit, mode, kind, db=False):
    """Return (scale, decibel, axis label) for a live graph, or None to leave it unchanged.

    kind is "time" (signed waveform), "amp" (peak spectrum amplitude) or "psd" (power per Hz).
    A signed waveform cannot be a decibel level, so the decibel modes show it in m/s².
    The decibel modes always plot spectra as levels; "db" is the older spectrum dB option
    and applies to the linear g and m/s² modes.
    """
    if mode not in range(1, len(GRAPH_UNITS)):
        return None
    factor = si_factor(unit, raw_unit)
    if factor is None:
        return None
    if mode >= 3:
        if kind == "time":
            return factor, False, "m/s²"
        name = "m/s²" if mode == 3 else "µm/s²"
        reference = _DB_REFERENCE[mode]
        scale = factor/reference
        if kind == "psd":
            return scale*scale, True, f"dB re 1 ({name})²/Hz"
        return scale, True, f"dB re 1 {name}"
    base = "g" if mode == 1 else "m/s²"
    scale = factor/G0 if mode == 1 else factor
    if kind == "time":
        return scale, False, base
    if kind == "psd":
        square = "g²" if mode == 1 else "(m/s²)²"
        return scale*scale, db, (f"dB re 1 {square}/Hz" if db else f"{square}/Hz")
    return scale, db, (f"dB re 1 {base}" if db else base)


def rms_text(value, unit, raw_unit, mode):
    if mode == 0:
        return f"{value:.5g}"
    factor = si_factor(unit, raw_unit)
    if factor is None:
        return "—"
    si = float(value)*factor
    if mode == 1:
        return f"{si/G0:.5g}"
    if mode == 2:
        return f"{si:.6g}"
    if si == 0:
        return "−∞"
    return f"{20*math.log10(si/(1e-6 if mode==3 else 1.0)):.2f}"
