import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch


@unittest.skipUnless(os.name == "nt", "Windows updater")
class UpdateInstallTests(unittest.TestCase):
    def setUp(self):
        from app import updater_main

        self.updater = updater_main
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.target = root / "CFORMA"
        self.archive = root / "CFORMA-update.zip"
        for name in ("_internal/obsolete.dat", "CFORMAUpdater.exe", "CFORMA.exe", "bin/local-ffmpeg.exe", "unins000.dat"):
            path = self.target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"previous")
        self.new_files = ("_internal/runtime.dll", "CFORMA.exe", "CFORMAUpdater.exe", "bin/qjs.exe", "update_config.json")
        self.make_package(self.new_files)
        self.launch = self.enterContext(patch.object(self.updater, "_launch_app"))

    def make_package(self, names):
        with zipfile.ZipFile(self.archive, "w") as archive:
            for name in names:
                archive.writestr(name, b"new")

    def apply(self):
        self.updater._apply_package(self.target, self.archive)

    def assert_previous(self):
        for name in ("CFORMA.exe", "CFORMAUpdater.exe", "_internal/obsolete.dat", "bin/local-ffmpeg.exe", "unins000.dat"):
            self.assertEqual((self.target / name).read_bytes(), b"previous")
        for name in ("bin/qjs.exe", "update_config.json", "_internal/runtime.dll"):
            self.assertFalse((self.target / name).exists())
        self.assertTrue(self.archive.exists())

    def test_replace_runtime_but_preserve_local_files_and_relaunch(self):
        self.apply()
        for name in self.new_files:
            self.assertEqual((self.target / name).read_bytes(), b"new")
        self.assertEqual((self.target / "bin/local-ffmpeg.exe").read_bytes(), b"previous")
        self.assertEqual((self.target / "unins000.dat").read_bytes(), b"previous")
        self.assertFalse((self.target / "_internal/obsolete.dat").exists())
        self.assertFalse((self.target / ".cforma-update/pending.json").exists())
        self.launch.assert_called_once_with(self.target, check_startup=True)

    def test_incomplete_package_preserves_install(self):
        self.make_package(("CFORMAUpdater.exe",))
        with self.assertRaisesRegex(RuntimeError, "Архив"):
            self.apply()
        self.assert_previous()

    def test_real_locked_executable_rolls_back_previous_replacements(self):
        with (self.target / "CFORMA.exe").open("rb"):
            with self.assertRaises(PermissionError):
                self.apply()
        self.assert_previous()
        self.launch.assert_called_once_with(self.target)
        self.apply()  # retry after the other instance releases the file
        self.assertEqual((self.target / "CFORMA.exe").read_bytes(), b"new")

    def test_failed_launch_restores_previous_app(self):
        self.launch.side_effect = [OSError("invalid executable"), None]
        with self.assertRaisesRegex(OSError, "invalid executable"):
            self.apply()
        self.assert_previous()
        self.assertEqual(self.launch.call_count, 2)

    def test_interrupted_install_recovers_before_next_package(self):
        self.launch.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.apply()
        journal = self.target / ".cforma-update/pending.json"
        self.assertTrue(json.loads(journal.read_text()))
        self.launch.side_effect = None
        self.make_package(("bin/qjs.exe",))
        with self.assertRaisesRegex(RuntimeError, "Архив"):
            self.apply()
        self.assert_previous()
        self.assertFalse(journal.exists())

    def test_concurrent_helper_leaves_active_transaction_intact(self):
        with self.updater._install_lock(self.target / ".cforma-update"):
            with self.assertRaisesRegex(RuntimeError, "другое обновление"):
                self.apply()
        self.assert_previous()
        self.launch.assert_not_called()
