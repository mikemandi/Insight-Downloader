import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication, QScrollArea

from app.core.media import MediaInfo, VideoFormat
from app.ui.main_window import MainWindow


class DownloadLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_scoped_proxy_retry_preserves_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            settings = QSettings(str(path / "prefs.ini"), QSettings.IniFormat)
            settings.setValue("auto_updates", False)
            settings.setValue("output_dir", directory)
            with patch("app.ui.main_window.app_settings", return_value=settings), patch.object(
                MainWindow, "_schedule_media_runtime_bootstrap"
            ):
                window = MainWindow()
            self.addCleanup(window.close)
            window.resize(720, 440)
            window.show()
            self.app.processEvents()
            sheet = window.bottom_sheet
            media = MediaInfo("https://www.youtube.com/watch?v=KHb-1Kysz08", "Концерт", "Автор",
                              "YouTube", 90, None, [VideoFormat(720, 30, "mp4", "avc1", None, None)])
            window._on_extract_success(media)

            def choose(button):
                closed = QSignalSpy(sheet.opened)
                button.click()
                self.assertTrue(closed.wait(1200))
                self.assertFalse(sheet.isVisible())

            with patch("app.ui.main_window.find_ffmpeg_dir", return_value=path), patch(
                "app.ui.main_window.DownloadWorker.start"
            ):
                for mode, quality in (("video", 720), ("mp3", "192"), ("wav", "48k16")):
                    with self.subTest(mode=mode):
                        window.mode_selector._buttons[mode].click()
                        idx = window.quality_combo.findData(quality)
                        self.assertGreaterEqual(idx, 0)
                        window.quality_combo.setCurrentIndex(idx)
                        window.download_button.click()
                        initial = window.download_worker
                        self.assertFalse(initial.direct_connection)
                        shown = QSignalSpy(sheet._anim.finished)
                        initial.proxy_failed.emit("Не удалось получить данные через прокси.")
                        self.assertTrue(shown.wait(1200))
                        self.assertTrue(sheet.direct_button.isVisible() and sheet.retry_button.isVisible())
                        self.assertIn("только для этой загрузки", sheet.message.text())
                        self.assertTrue(sheet.rect().contains(sheet.sheet.geometry()))
                        # The button can be clicked before the old thread's finished signal arrives.
                        choose(sheet.direct_button)
                        self.assertIs(window.download_worker, initial)
                        initial.finished.emit()
                        direct = window.download_worker
                        self.assertIsNot(initial, direct)
                        self.assertTrue(direct.direct_connection)
                        self.assertEqual((direct.url, direct.mode, direct.height, direct.audio_quality, direct.output_dir),
                                         (initial.url, mode, initial.height, initial.audio_quality, path))
                        direct.failed.emit("Нет соединения")
                        direct.finished.emit()
                        self.assertFalse(sheet.direct_button.isVisible())
                        choose(sheet.close_button)
                        window.download_button.click()
                        normal = window.download_worker
                        self.assertFalse(normal.direct_connection)
                        normal.proxy_failed.emit("Нет соединения")
                        normal.finished.emit()
                        choose(sheet.retry_button)
                        self.assertFalse(window.download_worker.direct_connection)
                        window.download_worker.cancelled.emit()
                        window.download_worker.finished.emit()

    def test_joining_background_media_engine_install(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory) / "prefs.ini"), QSettings.IniFormat)
            settings.setValue("auto_updates", False)
            with patch("app.ui.main_window.app_settings", return_value=settings), patch.object(
                MainWindow, "_schedule_media_runtime_bootstrap"
            ):
                window = MainWindow()
            self.addCleanup(window.close)
            window.show()
            media = MediaInfo("https://example.com/v", "Название", "", "Источник", 20, None)
            window._on_extract_success(media)
            with patch("app.ui.main_window.find_ffmpeg_dir", return_value=None), patch(
                "app.ui.main_window.MediaRuntimeInstallWorker.start"
            ), patch("app.ui.main_window.DownloadWorker.start"):
                window._bootstrap_media_runtime()
                runtime = window.runtime_bootstrap_worker
                runtime.status.emit("Скачиваем медиадвижок…")
                runtime.progress.emit(25, 100)
                window.download_button.click()
                self.assertTrue(window.cancel_button.isVisible())
                self.assertEqual(window.status_label.fullText(), "Скачиваем медиадвижок…")
                self.assertEqual(window.percent_label.text(), "25%")
                started = window._activity_started
                runtime.status.emit("Проверяем целостность…")
                self.assertFalse(window.progress.isVisible())
                self.assertTrue(window.activity_spinner.isVisible())
                runtime.succeeded.emit(directory)
                self.assertIsNotNone(window.download_worker)
                self.assertEqual(window._activity_started, started)
                window.download_worker.cancelled.emit()
                window.download_worker.finished.emit()

    def test_idle_analysis_wait_tracks_and_retry_from_the_window(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            settings = QSettings(str(path / "prefs.ini"), QSettings.IniFormat)
            settings.setValue("auto_updates", False)
            settings.setValue("output_dir", directory)
            with patch("app.ui.main_window.app_settings", return_value=settings), patch.object(
                MainWindow, "_schedule_media_runtime_bootstrap"
            ):
                window = MainWindow()
            self.addCleanup(window.close)
            window.resize(720, 440)
            window.show()
            self.app.processEvents()
            scroll = window.findChild(QScrollArea)
            bounds = window.action_bar.geometry()
            self.assertFalse(window.download_button.isVisible())
            self.assertEqual(window.folder_value.fullText(), directory)
            self.assertTrue(window.folder_button.isVisible())
            self.assertFalse(window._elapsed_timer.isActive())

            url = "https://example.com/v"
            window.url_input.setText(url)
            with patch("app.ui.main_window.ExtractWorker.start"):
                window.analyze_button.click()
            self.assertFalse(window.action_stack.isVisible())
            self.assertTrue(window.folder_button.isEnabled())
            window.extract_worker.failed.emit("Нет соединения")
            window.extract_worker.finished.emit()
            self.assertFalse(window.bottom_sheet.isHidden())
            self.assertEqual(window.quality_combo.currentText(), "Доступно после анализа")
            closed = QSignalSpy(window.bottom_sheet.opened)
            window.bottom_sheet.close_button.click()
            self.assertTrue(closed.wait(1200))

            with patch("app.ui.main_window.ExtractWorker.start"):
                window.analyze_button.click()
            window.extract_worker.succeeded.emit(MediaInfo(url, "Концерт", "Автор", "Источник", 90, None))
            window.extract_worker.finished.emit()
            self.assertTrue(window.download_button.isVisible())
            self.assertTrue(window.folder_button.isVisible())

            with patch("app.ui.main_window.find_ffmpeg_dir", return_value=path), patch(
                "app.ui.main_window.DownloadWorker.start"
            ):
                window.download_button.click()
                worker = window.download_worker
                worker.status.emit("Источник запросил паузу · 5 с")
                self.assertEqual(window.status_label.fullText(), "Источник запросил паузу · 5 с")
                self.assertTrue(window.activity_spinner.isVisible())
                self.assertTrue(window.cancel_button.isEnabled())
                self.assertFalse(window.percent_label.isVisible())
                self.assertFalse(window.progress.isVisible())
                self.assertTrue(window._elapsed_timer.isActive())
                with patch("app.ui.main_window.time.monotonic", return_value=window._activity_started + 5):
                    window._elapsed_timer.timeout.emit()
                self.assertEqual(window.elapsed_label.text(), "Прошло 0:05")

                worker.progress.emit({"title": "Скачиваем видео", "downloaded": 250, "total": None})
                self.assertFalse(window.percent_label.isVisible())
                self.assertIn("250 B", window.stats_label.fullText())
                worker.progress.emit({"title": "Скачиваем видео", "downloaded": 400, "total": 800,
                                      "total_estimated": True, "speed": 20, "eta": 20})
                self.assertEqual(window.percent_label.text(), "≈ 50%")
                self.assertTrue(window.progress.isVisible())
                self.assertFalse(window.activity_spinner.isVisible())
                self.assertIn("Осталось", window.stats_label.fullText())
                worker.progress.emit({"title": "Скачиваем аудио", "downloaded": 4, "total": 16})
                self.assertEqual(window.status_label.fullText(), "Скачиваем аудио")
                self.assertEqual(window.percent_label.text(), "25%")
                self.assertNotIn("Осталось", window.stats_label.fullText())
                worker.status.emit("Объединяем дорожки…")
                self.assertFalse(window.percent_label.isVisible())
                self.assertTrue(window.activity_spinner.isVisible())
                self.assertEqual(window.action_bar.geometry(), bounds)
                self.assertEqual(scroll.verticalScrollBar().maximum(), 0)

                with patch.object(worker, "isRunning", return_value=True), patch.object(worker, "cancel") as cancel:
                    window.cancel_button.click()
                    cancel.assert_called_once()
                worker.status.emit("Сохраняем файл…")
                self.assertEqual(window.status_label.fullText(), "Отменяем загрузку…")
                worker.cancelled.emit()
                worker.finished.emit()
                self.assertFalse(window._elapsed_timer.isActive())
                self.assertFalse(window.activity_spinner.isVisible())
                self.assertTrue(window.download_button.isEnabled())

                window.download_button.click()
                self.assertEqual(window.elapsed_label.text(), "Прошло 0:00")
                window.download_worker.succeeded.emit(str(path / "result.mp4"))
                window.download_worker.finished.emit()
                self.assertTrue(window.open_folder_button.isVisible())
                self.assertFalse(window._elapsed_timer.isActive())
                window.url_input.clear()
                self.assertTrue(window.folder_button.isVisible())
                self.assertFalse(window.download_button.isVisible())
                self.assertEqual(window.action_bar.geometry(), bounds)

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
