"""Dynaspede logo in the header, splash screen and application icon, with a fallback when the file is missing."""
import os,pathlib,sys,unittest
from unittest import mock
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"python"))
from PySide6 import QtGui,QtWidgets
import branding


def app():return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class TestBranding(unittest.TestCase):
    def test_logo_file_and_pixmap(self):
        app();self.assertTrue(branding.path(branding.LOGO).is_file())
        pixmap=branding.logo_pixmap(36);self.assertEqual(pixmap.devicePixelRatio(),2.0)
        size=pixmap.deviceIndependentSize();self.assertEqual(round(size.height()),36);self.assertEqual(round(size.width()),135)      # 300 x 80 banner
        image=pixmap.toImage();self.assertEqual(image.pixelColor(0,0).alpha(),0,"rounded corner")
        centre=image.pixelColor(image.width()//2,3);self.assertEqual((centre.red(),centre.green(),centre.blue()),(255,94,20))        # brand orange

    def test_icon_has_every_size(self):
        app();icon=branding.brand_icon();self.assertEqual(sorted(s.width() for s in icon.availableSizes()),[16,24,32,48,64,128,256])
        corner=icon.pixmap(64,64).toImage().pixelColor(0,0);self.assertEqual(corner.alpha(),0)

    def test_dashboard_header_splash_and_icon(self):
        app()
        from dashboard import Dashboard,app_icon
        from splash import Splash
        win=Dashboard();mark=win.findChild(QtWidgets.QLabel,"logo")
        try:
            self.assertFalse(mark.pixmap().isNull());self.assertEqual(mark.height(),36);self.assertEqual(mark.text(),"")
            self.assertEqual(len(app_icon().availableSizes()),7)
        finally:win.close()
        s=Splash();self.assertIsNotNone(s.logo);s.close()

    def test_falls_back_without_the_logo_file(self):
        app()
        with mock.patch.object(branding,"path",return_value=pathlib.Path("missing.png")):
            self.assertIsNone(branding.logo_pixmap(36));self.assertIsNone(branding.brand_icon())
            from dashboard import Dashboard,app_icon
            from splash import Splash
            win=Dashboard()
            try:
                self.assertEqual(win.findChild(QtWidgets.QLabel,"logo").text(),"VA");self.assertFalse(app_icon().isNull())
            finally:win.close()
            s=Splash();self.assertIsNone(s.logo);s.grab();s.close()


if __name__=="__main__":unittest.main()
