"""Animated start-up splash screen: a live-looking vibration trace, product mark and a progress bar.

The splash is shown before the heavy imports and keeps animating through `pump()` calls while the
main window is built. Animation is driven by the wall clock, so a short stall never makes it jump back.
"""
import math
import time
from PySide6 import QtCore, QtGui, QtWidgets

NAVY = QtGui.QColor("#12263e")
BLUE = QtGui.QColor("#1769d2")
LIGHT = QtGui.QColor("#a9bdd3")
TRACE = QtGui.QColor("#5aa9ff")


class Splash(QtWidgets.QWidget):
    WIDTH, HEIGHT = 560, 330

    def __init__(self, title="VIBRATION DAS", subtitle="Loading"):
        flags = (QtCore.Qt.WindowType.SplashScreen | QtCore.Qt.WindowType.FramelessWindowHint
                 | QtCore.Qt.WindowType.WindowStaysOnTopHint)
        super().__init__(None, flags)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.title, self.message = title, subtitle
        import branding
        self.logo = branding.logo_pixmap(58)
        self.progress = 0.0          # shown progress, eased towards the target
        self.target = 0.04
        self.started = time.monotonic()
        self._closing = False
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)
        screen = QtGui.QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.center().x() - self.WIDTH//2, area.center().y() - self.HEIGHT//2)
        self.setWindowOpacity(0.0)

    # ---- progress ----
    def step(self, message, fraction):
        """Show a new status line and move the bar towards `fraction` (0..1), then repaint now."""
        self.message = message
        self.target = max(self.target, min(1.0, fraction))
        self.pump()

    def pump(self):
        self.tick()
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def elapsed(self):
        return time.monotonic() - self.started

    def tick(self):
        t = self.elapsed()
        if not self._closing:
            self.setWindowOpacity(min(1.0, t/0.25))          # fade in
        # ease the bar; it never overtakes the real progress
        self.progress += (self.target - self.progress)*0.14
        self.update()

    # ---- finishing ----
    def finish(self, window=None, minimum=1.6):
        """Keep the splash up for at least `minimum` seconds in total, then fade out and show the window."""
        self.step("Ready", 1.0)
        while self.elapsed() < minimum or self.progress < 0.985:
            self.pump()
            QtCore.QThread.msleep(8)
        self._closing = True
        if window is not None:
            window.show()
        start = time.monotonic()
        while time.monotonic() - start < 0.28:
            self.setWindowOpacity(max(0.0, 1.0 - (time.monotonic() - start)/0.28))
            QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
            QtCore.QThread.msleep(8)
        self.timer.stop()
        self.close()
        if window is not None:
            window.raise_()
            window.activateWindow()

    # ---- drawing ----
    def paintEvent(self, event):
        t = self.elapsed()
        w, h = self.width(), self.height()
        q = QtGui.QPainter(self)
        q.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        card = QtCore.QRectF(8, 8, w-16, h-16)
        # soft shadow
        for i in range(8, 0, -1):
            q.setPen(QtCore.Qt.PenStyle.NoPen)
            q.setBrush(QtGui.QColor(0, 0, 0, 7))
            q.drawRoundedRect(card.adjusted(-i, -i+3, i, i+3), 16+i, 16+i)
        gradient = QtGui.QLinearGradient(0, 0, 0, h)
        gradient.setColorAt(0, QtGui.QColor("#16304f"))
        gradient.setColorAt(1, NAVY)
        q.setBrush(gradient)
        q.drawRoundedRect(card, 16, 16)

        # Dynaspede logo banner when available, otherwise the drawn product mark
        if self.logo is not None:
            q.drawPixmap(QtCore.QPointF(40, 38), self.logo)
            title_x = 40 + self.logo.deviceIndependentSize().width() + 22
        else:
            mark = QtCore.QRectF(40, 38, 58, 58)
            q.setBrush(BLUE)
            q.drawRoundedRect(mark, 13, 13)
            path = QtGui.QPainterPath()
            path.moveTo(mark.left()+mark.width()*.12, mark.top()+mark.height()*.55)
            for k in range(1, 9):
                path.lineTo(mark.left()+mark.width()*(.12+.76*k/8),
                            mark.top()+mark.height()*(.5+(.28 if k % 2 else -.28)*(1 if k < 7 else .4)))
            pen = QtGui.QPen(QtGui.QColor("white"), 3.4)
            pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
            q.setPen(pen)
            q.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            q.drawPath(path)
            title_x = 114

        font = QtGui.QFont("Segoe UI", 20, QtGui.QFont.Weight.Bold)
        q.setFont(font)
        q.setPen(QtGui.QColor("white"))
        q.drawText(QtCore.QRectF(title_x, 38, w-title_x-40, 58), QtCore.Qt.AlignmentFlag.AlignVCenter, self.title)

        # animated waveform: a few tones that scroll and breathe, fading in from the left
        top, bottom = 118, 232
        mid = (top+bottom)/2
        left, right = 40, w-40
        q.setClipRect(QtCore.QRectF(left, top, right-left, bottom-top))
        q.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 18), 1))
        for i in range(5):
            y = top + (bottom-top)*i/4
            q.drawLine(QtCore.QPointF(left, y), QtCore.QPointF(right, y))
        for layer, (alpha, width, speed, offset) in enumerate(((70, 1.4, 1.0, 0.0), (255, 2.2, 1.35, 1.7))):
            wave = QtGui.QPainterPath()
            n = 150
            for i in range(n+1):
                x = left + (right-left)*i/n
                u = i/n
                phase = u*14 - t*4.2*speed + offset
                envelope = 0.55 + 0.45*math.sin(t*1.3 + offset)
                v = (math.sin(phase) + 0.45*math.sin(phase*2.3 + t*2.0) + 0.25*math.sin(phase*5.1 - t*3.1))
                v *= envelope*math.sin(math.pi*min(1.0, u*1.0))**0.6
                y = mid - v*(bottom-top)*0.30
                wave.moveTo(x, y) if i == 0 else wave.lineTo(x, y)
            colour = QtGui.QColor(TRACE)
            colour.setAlpha(alpha)
            q.setPen(QtGui.QPen(colour, width, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.RoundCap, QtCore.Qt.PenJoinStyle.RoundJoin))
            q.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            q.drawPath(wave)
        q.setClipping(False)

        # status line and progress bar
        q.setFont(QtGui.QFont("Segoe UI", 9))
        q.setPen(LIGHT)
        dots = "." * (int(t*3) % 4)
        q.drawText(QtCore.QRectF(40, 250, w-80, 20), QtCore.Qt.AlignmentFlag.AlignVCenter,
                   self.message + ("" if self.message == "Ready" else dots))
        bar = QtCore.QRectF(40, 280, w-80, 6)
        q.setPen(QtCore.Qt.PenStyle.NoPen)
        q.setBrush(QtGui.QColor(255, 255, 255, 30))
        q.drawRoundedRect(bar, 3, 3)
        filled = QtCore.QRectF(bar.left(), bar.top(), max(6.0, bar.width()*self.progress), bar.height())
        shine = QtGui.QLinearGradient(filled.left(), 0, filled.right(), 0)
        shine.setColorAt(0, BLUE)
        shine.setColorAt(1, TRACE)
        q.setBrush(shine)
        q.drawRoundedRect(filled, 3, 3)
        # moving highlight so the bar looks alive even while the work is busy
        glow = (t*0.9) % 1.4 - 0.2
        x = filled.left() + filled.width()*glow
        q.setClipRect(filled)
        highlight = QtGui.QLinearGradient(x-30, 0, x+30, 0)
        highlight.setColorAt(0, QtGui.QColor(255, 255, 255, 0))
        highlight.setColorAt(0.5, QtGui.QColor(255, 255, 255, 90))
        highlight.setColorAt(1, QtGui.QColor(255, 255, 255, 0))
        q.setBrush(highlight)
        q.drawRect(QtCore.QRectF(x-30, bar.top(), 60, bar.height()))
        q.end()
