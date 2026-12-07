import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication, QLabel

from app.core.update_service import UpdateInfo
from app.ui.main_window import MainWindow
from app.ui.update_dialog import UpdateDialog


class UpdateUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.settings = QSettings(str(Path(directory) / "user.ini"), QSettings.IniFormat)
        self.enterContext(patch("app.ui.main_window.app_settings", return_value=self.settings))
        self.enterContext(patch.object(MainWindow, "_schedule_media_runtime_bootstrap"))
        self.enterContext(patch("app.ui.main_window.updates_configured", return_value=True))
        self.notify = self.enterContext(patch.object(MainWindow, "_notify_update"))
        self.start_check = self.enterContext(patch("app.ui.main_window.UpdateCheckWorker.start"))
        self.info = UpdateInfo("99.1", "v99.1", "CFORMA", "Изменения", "", "https://example.org/pkg", 123, None)

    def window(self):
        window = MainWindow()
        window.show()
        self.addCleanup(window.close)
        self.app.processEvents()
        return window

    def test_startup_periodic_and_manual_discovery(self):
        # Some older versions saved a check timestamp even when a release was available.
        self.settings.setValue("last_update_check", 4_000_000_000)
        window = self.window()
        self.assertTrue(window._update_timer.isActive())
        window._update_timer.timeout.emit()
        window._manual_update_check()
        self.assertEqual(self.start_check.call_count, 1)
        worker = window.update_check_worker
        worker.found.emit(self.info)
        worker.finished.emit()
        self.assertEqual(window._update_timer.interval(), window.UPDATE_INTERVAL_MS)
        self.assertTrue(window.update_button.isVisible())
        self.notify.assert_called_once()
        QTimer.singleShot(0, lambda: window.update_dialog.later_button.click())
        window.update_button.click()
        self.assertTrue(window.update_button.isVisible())
        window._update_timer.timeout.emit()
        self.assertEqual(self.start_check.call_count, 2)
        worker = window.update_check_worker
        worker.failed.emit("Сеть недоступна")
        worker.finished.emit()
        self.assertEqual(window._update_timer.interval(), window.UPDATE_RETRY_MS)
        self.assertEqual(window.update_info, self.info)
        window._set_auto_updates(False)
        self.assertFalse(window._update_timer.isActive())
        window._manual_update_check()
        worker = window.update_check_worker
        worker.found.emit(self.info)
        worker.finished.emit()
        self.assertFalse(window._update_timer.isActive())
        self.assertEqual(self.notify.call_count, 1)
        window._set_auto_updates(True)
        self.assertEqual(self.start_check.call_count, 4)
        worker = window.update_check_worker
        worker.up_to_date.emit()
        worker.finished.emit()
        self.assertFalse(window.update_button.isVisible())

    def test_cached_version_without_auto_checks_revalidates_before_opening(self):
        self.settings.setValue("auto_updates", False)
        self.settings.setValue("available_update_version", self.info.version)
        window = self.window()
        self.assertTrue(window.update_button.isVisible())
        self.assertIsNone(window.update_info)
        window.update_button.click()
        self.assertFalse(window.update_button.isEnabled())
        worker = window.update_check_worker
        worker.failed.emit("Offline")
        worker.finished.emit()
        self.assertTrue(window.update_button.isEnabled())
        self.assertIsNone(window.update_info)
        window.update_button.click()
        worker = window.update_check_worker
        worker.up_to_date.emit()
        worker.finished.emit()
        self.assertFalse(window.update_button.isVisible())
        self.assertFalse(self.settings.contains("available_update_version"))
        self.settings.setValue("available_update_version", "0.0.1")
        self.assertFalse(self.window().update_button.isVisible())

    def test_unknown_size_and_official_installer_on_permission_failure(self):
        self.settings.setValue("auto_updates", False)
        window = self.window()
        url = "https://github.com/mikemandi/CFORMA/releases/tag/v99.1"
        info = replace(self.info, page_url=url, size=0)
        dialog = window.update_dialog = UpdateDialog(info, window)
        dialog.show()
        self.assertFalse(any("0 B" in label.text() for label in dialog.findChildren(QLabel)))
        self.assertFalse(dialog.release_button.isVisible())
        denied = RuntimeError("Нужны права администратора")
        denied.__cause__ = PermissionError()
        with patch("app.ui.main_window.launch_self_update", side_effect=denied):
            window._update_downloaded("verified.zip")
        self.assertTrue(dialog.release_button.isVisible() and dialog.install_button.isEnabled())
        with patch("app.ui.update_dialog.QDesktopServices.openUrl") as open_url:
            dialog.release_button.click()
            self.assertEqual(open_url.call_args.args[0].toString(), url)
            for bad_url in (url.replace("https:", "http:"), url.replace("CFORMA", "Other"),
                            url + "?redirect=1", url + "/../../elsewhere"):
                dialog.info = replace(info, page_url=bad_url)
                dialog.set_error("Ошибка доступа", offer_installer=True)
                self.assertFalse(dialog.release_button.isVisible())
                dialog._open_release_page()
            self.assertEqual(open_url.call_count, 1)
        dialog.accept()

    def test_install_from_nested_settings_waits_for_media_then_closes_dialogs(self):
        self.settings.setValue("auto_updates", False)
        window = self.window()
        window._update_found(self.info)
        self.enterContext(patch("app.ui.main_window.can_self_update", return_value=True))
        self.enterContext(patch("app.ui.main_window.UpdateDownloadWorker.start"))
        handoff = self.enterContext(patch("app.ui.main_window.launch_self_update"))
        cancel = self.enterContext(patch.object(window, "cancel_download"))
        observed = {}

        def try_install():
            dialog = window.update_dialog
            observed["busy"] = not dialog.install_button.isEnabled() and dialog.later_button.isEnabled()
            window._pending_download_after_runtime = False
            window._refresh_install_state()
            dialog.install_button.click()
            worker = window.update_download_worker
            # A background operation may start while the package is being fetched.
            window._pending_download_after_runtime = True
            worker.succeeded.emit("verified-package.zip")
            worker.finished.emit()
            observed["waiting"] = dialog.isVisible() and not handoff.called
            window._pending_download_after_runtime = False
            window._refresh_install_state()

        def open_from_settings():
            settings = window.settings_dialog
            observed["manual"] = settings.check_button.isVisible() and settings.check_button.isEnabled()
            window._pending_download_after_runtime = True
            QTimer.singleShot(0, try_install)
            settings.view_update.click()

        watchdog = QTimer()
        watchdog.setSingleShot(True)
        def dismiss_if_stuck():
            if window.update_dialog:
                window.update_dialog.accept()
            if window.settings_dialog:
                window.settings_dialog.accept()
        watchdog.timeout.connect(dismiss_if_stuck)
        watchdog.start(2000)
        QTimer.singleShot(0, open_from_settings)
        window._show_settings()
        watchdog.stop()
        self.assertEqual(observed, {"manual": True, "busy": True, "waiting": True})
        handoff.assert_called_once_with("verified-package.zip", self.info.version)
        cancel.assert_not_called()
        self.assertFalse(window.isVisible())
        self.assertIsNone(window.settings_dialog)
        self.assertIsNone(window.update_dialog)
