"""Brand assets: the Dynaspede logo banner and the application icon cut from its emblem."""
import pathlib
import sys
from PySide6 import QtCore, QtGui

LOGO = "dynaspede_logo.png"
# Emblem square inside the 300x80 banner (x, y, size), used for the window / taskbar / exe icon.
EMBLEM = (25, 10, 60)


def path(name):
    """Asset file, both from the source tree and from the packaged app."""
    base = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).resolve().parent))
    return base / "assets" / name


def _logo():
    image = QtGui.QImage(str(path(LOGO)))
    return None if image.isNull() else image


def logo_pixmap(height, radius=6, ratio=2.0):
    """The banner scaled to `height` device-independent pixels with rounded corners, or None if the file is missing."""
    image = _logo()
    if image is None:
        return None
    scaled = image.scaledToHeight(round(height*ratio), QtCore.Qt.TransformationMode.SmoothTransformation)
    pixmap = QtGui.QPixmap(scaled.size())
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    clip = QtGui.QPainterPath()
    clip.addRoundedRect(QtCore.QRectF(0, 0, scaled.width(), scaled.height()), radius*ratio, radius*ratio)
    painter.setClipPath(clip)
    painter.drawImage(0, 0, scaled)
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def brand_icon():
    """Window / taskbar icon: the emblem on the brand orange, or None if the logo file is missing."""
    image = _logo()
    if image is None:
        return None
    x, y, size = EMBLEM
    square = image.copy(x, y, size, size)
    icon = QtGui.QIcon()
    for n in (16, 24, 32, 48, 64, 128, 256):
        scaled = square.scaled(n, n, QtCore.Qt.AspectRatioMode.IgnoreAspectRatio, QtCore.Qt.TransformationMode.SmoothTransformation)
        pixmap = QtGui.QPixmap(n, n)
        pixmap.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(pixmap)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        clip = QtGui.QPainterPath()
        clip.addRoundedRect(QtCore.QRectF(0, 0, n, n), n*.2, n*.2)
        painter.setClipPath(clip)
        painter.drawImage(0, 0, scaled)
        painter.end()
        icon.addPixmap(pixmap)
    return icon
