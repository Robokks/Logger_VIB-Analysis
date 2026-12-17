"""Build the Windows executable of the workstation with PyInstaller (one folder, no console window).

    .venv\\Scripts\\python.exe scripts\\build_exe.py

Result: dist\\VibrationDAS\\VibrationDAS.exe (start it with  --jki --connect  for the JKI source).
The native engine DLL (target\\release\\vibration_engine.dll) is bundled when it has been built.
"""
import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DIST = ROOT / "dist"
NAME = "VibrationDAS"
# Qt parts the workstation never uses; leaving them out keeps the package much smaller.
EXCLUDES = ["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtQuick", "PySide6.QtQml",
            "PySide6.Qt3DCore", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtMultimedia", "PySide6.QtBluetooth",
            "PySide6.QtSql", "PySide6.QtTest", "tkinter", "matplotlib", "pytest"]
# Modules the dashboard loads only when a feature is used.
HIDDEN = ["jki_sgl", "jki_monitor", "jki_status", "jki_waveform_transport", "jki_stream_reader", "daq_input", "network_stream_transport",
          "nw_adapter", "tdms_recording", "scipy_live", "offline_random", "offline_review", "offline_sine", "offline_transient",
          "recorded_batch", "run_review", "run_data", "word_chart", "live_filter", "splash", "view_motion", "branding", "hover_popup", "acceleration_units",
          "nwstreams", "nidaqmx", "nptdms", "pyuff", "openpyxl", "docx", "scipy.special._cdflib", "scipy.signal"]


def make_icon():
    """Draw the application icon with Qt and save it as .ico (skipped quietly if Qt cannot write it)."""
    BUILD.mkdir(exist_ok=True)
    target = BUILD / "vibration_das.ico"
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(ROOT / "python"))
    try:
        from PySide6 import QtGui
        import dashboard
        app = QtGui.QGuiApplication.instance() or QtGui.QGuiApplication([])
        image = dashboard.app_icon().pixmap(256, 256).toImage()
        if image.save(str(target), "ICO"):
            return target
    except Exception as exc:   # the icon is cosmetic
        print("Icon not created:", exc)
    return None


def main():
    if shutil.which("pyinstaller") is None:
        try:
            import PyInstaller  # noqa: F401
        except ImportError:
            sys.exit("PyInstaller is missing. Install it with:  .venv\\Scripts\\pip install -r python\\requirements-build.txt")
    icon = make_icon()
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", NAME,
               "--distpath", str(DIST), "--workpath", str(BUILD / "pyinstaller"), "--specpath", str(BUILD),
               "--paths", str(ROOT / "python")]
    if icon:
        command += ["--icon", str(icon)]
    dll = ROOT / "target" / "release" / "vibration_engine.dll"
    if dll.is_file():
        command += ["--add-binary", f"{dll};."]
    else:
        print("Note: target\\release\\vibration_engine.dll was not found; the exe will run on the SciPy backend only.")
    command += ["--add-data", f"{ROOT / 'python' / 'assets'};assets"]
    for module in EXCLUDES:
        command += ["--exclude-module", module]
    for module in HIDDEN:
        command += ["--hidden-import", module]
    command.append(str(ROOT / "python" / "dashboard_scipy.py"))
    print(" ".join(command))
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode:
        sys.exit(result.returncode)
    exe = DIST / NAME / f"{NAME}.exe"
    print(f"\nBuilt {exe}  ({exe.stat().st_size/1e6:.1f} MB launcher; folder {sum(p.stat().st_size for p in exe.parent.rglob('*') if p.is_file())/1e6:.0f} MB)")


if __name__ == "__main__":
    main()
