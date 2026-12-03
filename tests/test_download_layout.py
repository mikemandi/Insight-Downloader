import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QScrollArea

from app.core.media import MediaInfo
from app.ui.main_window import MainWindow


class DownloadLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_controls_and_scroll_area_through_download_cycle(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            settings = QSettings(str(path / "prefs.ini"), QSettings.IniFormat)
            settings.setValue("auto_updates", False)
            with patch("app.ui.main_window.app_settings", return_value=settings), patch.object(
                MainWindow, "_schedule_media_runtime_bootstrap"
            ):
                window = MainWindow()
            self.addCleanup(window.close)
            window.show()
            media = MediaInfo("https://example.com/v", "Название видео " * 15, "Автор", "Источник", 122, None)
            window._on_extract_success(media)
            scroll = window.findChild(QScrollArea)
            for width, height in ((1040, 718), (900, 600), (720, 440)):
                with self.subTest(width=width, height=height):
                    window.resize(width, height)
                    window._set_state_page(0)
                    self.app.processEvents()
                    bounds = window.action_bar.geometry()
                    scroll_max = scroll.verticalScrollBar().maximum()
                    if height == 718:
                        self.assertEqual(scroll_max, 0)
                    window._set_download_active(True)
                    window._set_state_page(1)
                    window._on_download_progress({"downloaded": 256, "total": 1024})
                    self.app.processEvents()
                    self.assertTrue(window.cancel_button.isVisible() and window.cancel_button.isEnabled())
                    self.assertFalse(window.download_button.isVisible())
                    self.assertEqual(window.action_bar.geometry(), bounds)
                    self.assertEqual(scroll.verticalScrollBar().maximum(), scroll_max)
                    window._on_download_cancelled()
                    window._on_download_finished()
                    self.assertTrue(window.download_button.isVisible() and window.download_button.isEnabled())
                    window._on_download_success(str(path / "track.mp3"))
                    self.app.processEvents()
                    self.assertTrue(window.open_folder_button.isVisible())
                    self.assertGreater(window.action_stack.x() - window.state_stack.geometry().right(), 10)
                    self.assertEqual(window.action_bar.geometry(), bounds)
                    self.assertEqual(scroll.verticalScrollBar().maximum(), scroll_max)
