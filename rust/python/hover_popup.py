"""Floating preview of one channel (time waveform and FFT) shown while the mouse rests on a graph.

The window never takes the mouse or focus, so the graph underneath keeps receiving the pointer; it closes as soon as
the pointer leaves the graph. Values use the same units, filter and dB settings as the main graphs.
"""
import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

OFFSET = 18   # distance from the pointer, so the pointer stays over the graph


class HoverPopup(QtWidgets.QFrame):
    SIZE = (500, 380)

    def __init__(self, owner):
        flags = (QtCore.Qt.WindowType.Tool | QtCore.Qt.WindowType.FramelessWindowHint
                 | QtCore.Qt.WindowType.WindowStaysOnTopHint | QtCore.Qt.WindowType.WindowDoesNotAcceptFocus)
        super().__init__(owner, flags)
        self.owner = owner
        self.channel = None
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFrameShape(QtWidgets.QFrame.Shape.Box)
        self.resize(*self.SIZE)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(4)
        self.title = QtWidgets.QLabel("")
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        layout.addWidget(self.title)
        self.time_plot = self._plot("Time (ms)")
        self.fft_plot = self._plot("Frequency (Hz)")
        self.time_line = self.time_plot.plot(pen=pg.mkPen("#1476b8", width=1))
        self.fft_line = self.fft_plot.plot(pen=pg.mkPen("#16937c", width=1))
        layout.addWidget(self.time_plot, 1)
        layout.addWidget(self.fft_plot, 1)

    def _plot(self, bottom):
        axis = type(self.owner.wave.getAxis("left"))   # the dashboard's own axis class: plain numbers, no "x0.001" prefixes
        p = pg.PlotWidget(axisItems={"bottom": axis(orientation="bottom"), "left": axis(orientation="left")})
        p.setMenuEnabled(False)
        p.setMouseEnabled(False, False)
        p.hideButtons()
        p.showGrid(x=True, y=True, alpha=.16)
        p.setLabel("bottom", bottom)
        p.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        return p

    # ---- showing ----
    def show_for(self, channel, global_pos):
        self.channel = channel
        self.restyle()
        self.refresh()
        if self.channel is None:
            return
        self.place(global_pos)
        self.show()
        self.raise_()

    def close_now(self):
        self.channel = None
        self.hide()

    def place(self, global_pos):
        """Beside the pointer, flipped to the other side when it would leave the screen."""
        screen = QtGui.QGuiApplication.screenAt(global_pos) or QtGui.QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        w, h = self.width(), self.height()
        x = global_pos.x() + OFFSET
        y = global_pos.y() + OFFSET
        if x + w > area.right():
            x = global_pos.x() - OFFSET - w
        if y + h > area.bottom():
            y = global_pos.y() - OFFSET - h
        self.move(max(area.left(), x), max(area.top(), y))

    def restyle(self):
        dark = self.owner.dark
        self.setStyleSheet("QFrame{background:%s;border:1px solid %s} QLabel{border:0;color:%s}" % (
            ("#192739", "#536c84", "#b8cbe0") if dark else ("#ffffff", "#a9b9ca", "#182b40")))
        for p in (self.time_plot, self.fft_plot):
            self.owner.style_plot(p)

    # ---- data ----
    def refresh(self):
        """Redraw from the newest displayed block; closes when the channel has no data."""
        owner, i = self.owner, self.channel
        if i is None or owner.displayed is None:
            self.close_now()
            return
        f, r = owner.displayed[0], owner.displayed[1]
        wave = getattr(owner, "message_wave", None)
        if wave is None:
            wave = f.data
        if not 0 <= i < wave.shape[0]:
            self.close_now()
            return
        names = owner.names
        self.title.setText(f"CH{i+1:03d}" + (f" · {names[i]}" if i < len(names) and names[i] != f"CH{i+1:03d}" else ""))
        t = np.arange(wave.shape[1])*1000/f.fs
        y, _ = owner.display_values(i, t, owner.view_wave(wave, i, f.fs))
        tx, ty = owner.reduce_display(t, y)
        self.time_line.setData(tx, ty)
        self.time_plot.setXRange(0, float(t[-1]) if len(t) else 1, padding=0)
        self.time_plot.setLabel("left", owner.unit_label(i, "time"))
        amplitude = r["amplitude"]
        if amplitude is None:
            self.fft_line.setData([], [])
            self.fft_plot.setLabel("left", "FFT: no data yet")
            return
        hz = r["frequency"]
        a, level = owner.display_values(i, hz, amplitude[i], True)
        if level or owner.db.isChecked():
            a = 20*np.log10(np.maximum(np.abs(a), 1e-30))
        log = owner.logfreq.isChecked()
        self.fft_plot.setLogMode(x=log, y=False)
        self.fft_line.setData(hz[1:] if log else hz, a[1:] if log else a)
        lo, hi = owner.limits(hz)
        if hi > lo:
            self.fft_plot.setXRange(*(np.log10([lo, hi]) if log else (lo, hi)), padding=0)
        self.fft_plot.setLabel("left", owner.unit_label(i, "amp"))
