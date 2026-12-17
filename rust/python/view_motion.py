"""Fluid live graphs: keep the user's zoom, calm the Y axis, and show a hover read-out.

* A zoom or pan made with the mouse is kept across live updates until Auto scale (or a change of
  channel set, units, filter or window length) resets it.
* In auto mode the Y range grows at once when the data need it and relaxes slowly, so the axis does not
  jitter on every update.
* Hovering a graph shows a thin line and the nearest value of the closest curve.
"""
import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore

RELAX = 0.18      # fraction of the gap closed per update when the range may shrink
PADDING = 0.06    # empty margin around the data, as a fraction of the span


class ViewMotion:
    def __init__(self, owner):
        self.owner = owner
        self.state = {}      # plot -> dict(manual, range, key)

    # ---- bookkeeping ----
    def _s(self, p):
        return self.state.setdefault(p, {"manual": False, "range": None, "key": None})

    def attach(self, p):
        """Remember that the user moved the view of this plot (mouse drag / wheel)."""
        self._s(p)
        p.getViewBox().sigRangeChangedManually.connect(lambda *_a, p=p: self.mark_manual(p))
        p.plotItem.autoBtn.clicked.connect(lambda *_a, p=p: self.reset(p))   # the "A" button in the corner

    def mark_manual(self, p):
        self._s(p)["manual"] = True

    def manual(self, p):
        return self._s(p)["manual"]

    def reset(self, p=None):
        for plot in ([p] if p is not None else list(self.state)):
            s = self._s(plot)
            s["manual"] = False
            s["range"] = None
            s["key"] = None

    def forget(self, p):
        self.state.pop(p, None)

    # ---- X axis ----
    def set_x(self, p, lo, hi):
        """Set the X range unless the user has zoomed or panned this plot."""
        if not self.manual(p):
            p.setXRange(lo, hi, padding=0)

    # ---- Y axis ----
    def smooth_y(self, p, key):
        """Calm auto-ranging for a live plot. `key` changes when the data scale changes (units, filter ...)."""
        s = self._s(p)
        if s["manual"] or getattr(p, "shared_range", False):
            return
        config = self.owner.graphs.config(p)["y"]
        if not config["auto"] or config["mode"] not in ("Default", "Linear", "dB"):
            return
        if p.plotItem.ctrl.logYCheck.isChecked():
            return
        lows, highs = [], []
        for item in p.plotItem.listDataItems():
            if not item.isVisible():
                continue
            low, high = item.dataBounds(1)
            if low is not None and high is not None and np.isfinite(low) and np.isfinite(high):
                lows.append(low)
                highs.append(high)
        if not lows:
            return
        low, high = min(lows), max(highs)
        span = high - low
        if span <= 0:
            span = max(abs(high), 1e-9)*0.2
        target = (low - span*PADDING, high + span*PADDING)
        current = s["range"]
        if current is None or s["key"] != key:
            new = target
        else:
            lo = target[0] if target[0] < current[0] else current[0] + (target[0] - current[0])*RELAX
            hi = target[1] if target[1] > current[1] else current[1] + (target[1] - current[1])*RELAX
            new = (lo, hi)
        s["range"], s["key"] = new, key
        p.setYRange(new[0], new[1], padding=0)

    # ---- hover read-out ----
    def nearest(self, p, pos):
        """The curve closest to the pointer: (record, x, y, number of curves, view point), or None."""
        curves = [(l, r) for l, r in self.owner.graphs.items.get(p, {}).get("curves", {}).items()
                  if l.isVisible() and l.xData is not None and len(l.xData)]
        if not curves:
            return None
        point = p.plotItem.vb.mapSceneToView(p.mapToScene(pos))
        x = 10**point.x() if p.plotItem.ctrl.logXCheck.isChecked() else point.x()
        best = None
        for _, r in curves:
            xs, ys = r["x"], r["y"]
            if len(xs) == 0 or len(xs) != len(ys):
                continue
            k = int(np.clip(np.searchsorted(xs, x), 1, len(xs)-1)) if len(xs) > 1 else 0
            if len(xs) > 1 and abs(xs[k-1]-x) < abs(xs[k]-x):
                k -= 1
            value = float(ys[k])
            if not np.isfinite(value):
                continue
            distance = abs(value - point.y())
            if best is None or distance < best[0]:
                best = (distance, r, float(xs[k]), value)
        return None if best is None else (best[1], best[2], best[3], len(curves), point)

    @staticmethod
    def channel_of(record):
        """Zero-based channel index of a curve record keyed "CH001", else None."""
        key = record.get("key", "")
        return int(key[2:]) - 1 if key.startswith("CH") and key[2:].isdigit() else None

    def hover(self, p, pos):
        s = self._s(p)
        if "hover" not in s:
            line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen((100, 116, 139, 150), width=1, style=QtCore.Qt.PenStyle.DotLine))
            text = pg.TextItem("", anchor=(0, 0), color="#64748b", fill=pg.mkBrush(255, 255, 255, 190) if not self.owner.dark else pg.mkBrush(25, 39, 57, 200))
            line.setZValue(50)
            text.setZValue(60)
            p.addItem(line, ignoreBounds=True)
            p.addItem(text, ignoreBounds=True)
            s["hover"] = (line, text)
        line, text = s["hover"]
        found = self.nearest(p, pos)
        if found is None:
            self.hide_hover(p)
            return
        r, bx, by, count, _ = found
        vb = p.plotItem.vb
        logx = p.plotItem.ctrl.logXCheck.isChecked()
        axis_x = p.getAxis("bottom").labelText or "x"
        axis_y = p.getAxis("left").labelText or "y"
        who = f"{r['key']}  " if count > 1 else ""
        unit_x = axis_x[axis_x.find("(")+1:axis_x.rfind(")")] if "(" in axis_x and ")" in axis_x else axis_x
        text.setPlainText(f"{who}{bx:,.5g} {unit_x}\n{by:.5g} {axis_y}")
        line.setValue(np.log10(max(bx, 1e-30)) if logx else bx)
        (xa, xb), (ya, yb) = vb.viewRange()
        text.setPos(xa + .02*(xb-xa), yb - .02*(yb-ya))
        line.show()
        text.show()

    def hide_hover(self, p):
        h = self._s(p).get("hover")
        if h:
            h[0].hide()
            h[1].hide()
