"""Run the workstation with Python live analysis. Native offline tools still need the DLL.

Options: --daq, --jki, --connect, --verify, --no-splash (also VIB_NO_SPLASH=1), --reset-settings.
The last used settings are restored at start and saved on connect and on exit.
"""
import os
import sys

_LOADED = {}


def _load():
    """Import the heavy modules (numpy, SciPy, pyqtgraph, dashboard). Done after the splash is on screen."""
    if not _LOADED:
        import dashboard as d
        import offline_random
        import scipy_live as backend
        _LOADED.update(d=d, offline_random=offline_random, backend=backend)
        globals().update(_LOADED)
    return _LOADED


def __getattr__(name):
    # Helper scripts use dashboard_scipy.d / .backend / .offline_random after importing this module.
    if name in ("d", "backend", "offline_random"):
        return _load()[name]
    raise AttributeError(name)


def _frozen_setup():
    """In the packaged .exe the native engine DLL sits next to the bundled libraries."""
    if getattr(sys, "frozen", False):
        import pathlib
        base = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(sys.executable).parent))
        for candidate in (base / "vibration_engine.dll", pathlib.Path(sys.executable).parent / "vibration_engine.dll"):
            if candidate.is_file():
                os.environ.setdefault("VE_DLL_PATH", str(candidate))
                break


_splash = None


def main():
    """Run the workstation; a start-up error is shown in a dialog (the packaged app has no console)."""
    try:
        return _run()
    except Exception:
        import traceback
        from PySide6 import QtWidgets
        text = traceback.format_exc()
        if _splash is not None:
            _splash.close()
        QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        QtWidgets.QMessageBox.critical(None, "Vibration DAS could not start", text[-1800:])
        return 1


def _run():
    global _splash
    _frozen_setup()
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    splash = None
    if "--no-splash" not in sys.argv and not os.environ.get("VIB_NO_SPLASH"):
        import splash as splash_module
        splash = _splash = splash_module.Splash()
        splash.show()
        splash.step("Starting", 0.06)

    def step(text, fraction):
        if splash is not None:
            splash.step(text, fraction)

    step("Loading analysis libraries", 0.15)
    modules = _load()
    d, backend, offline_random = modules["d"], modules["backend"], modules["offline_random"]
    step("Preparing live analysis", 0.60)
    d.load_dll = lambda path: None
    d.MultiEngine, d.Sine, d.Shock = backend.Engine, backend.Sine, backend.Shock
    original = offline_random.live_product

    def live(f, r, ch, name, division, dll=None):
        if name != 'Octave RMS':
            return original(f, r, ch, name, division, dll)
        if r['psd'] is None:
            return None
        hz = r['frequency']
        return (*backend.octave(None, r['psd'][ch], f.fs, division, max(1, hz[1]), hz[-1]), 'Frequency (Hz)', 'RMS')
    offline_random.live_product = live

    class Workstation(d.Dashboard):
        def navigate(self, i):
            super().navigate(i)
            if i == 0:
                self.analysis.setCurrentIndex(0)

    app.setStyle('Fusion')
    app.setWindowIcon(d.app_icon())
    step("Building workspace", 0.78)
    win = Workstation(None)
    # Last used settings come back by themselves; flags below only add to them.
    restored = win.restore_settings(load="--reset-settings" not in sys.argv)
    if not restored:
        win.layout_mode.setCurrentText('Grid')
        win.host.setText('127.0.0.1')
        win.port.setValue(5501)
    if '--daq' in sys.argv and win.transport.currentText() != 'NI-DAQmx':
        win.transport.setCurrentText('NI-DAQmx')
        win.nav.setCurrentIndex(4)
    if '--jki' in sys.argv:
        sys.setswitchinterval(.0005)
        if not restored or win.transport.currentText() != 'JKI SGL':
            # First JKI start: JKI defaults. Saved settings are never overwritten.
            win.transport.setCurrentText('JKI SGL')
            win.jki_rate.setValue(50000)
            win.host.setText('192.168.5.222')
            win.saved_selection = set(range(160))
            win.grid_size.setCurrentText('4')
            rows = win.channel_rows()
            for row in rows:
                if row[3] == 'g' and row[7] == '1':   # untouched default row: the JKI source sends volts
                    row[3] = 'V'
            win.config.put(rows)

    def retitle(*_):
        kind = win.transport.currentText()
        win.setWindowTitle('Vibration DAS' if kind == 'TCP VIB1' else
                           f'Vibration DAS | {kind}' + ('' if kind == 'NI-DAQmx' else f' | {win.host.text()}'))
    win.transport.currentTextChanged.connect(retitle)
    win.host.editingFinished.connect(retitle)
    retitle()
    step("Opening workstation", 0.92)
    if splash is not None:
        splash.finish(win)
    else:
        win.show()
    if '--connect' in sys.argv:
        d.QtCore.QTimer.singleShot(500, win.connect_source)
    if '--verify' in sys.argv:
        import verify_live
        verify_live.start(win)
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
