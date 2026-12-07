import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.package_legacy_update import package_legacy_update


class LegacyUpdatePackageTests(unittest.TestCase):
    def test_old_restart_name_and_verified_installer(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            setup, helper = root / "CFORMASetup.exe", root / "CFORMAUpdater.exe"
            setup.write_bytes(b"installer")
            helper.write_bytes(b"migration helper")
            archive = package_legacy_update(setup, helper, root)
            self.assertEqual(archive.name, "InsightDownloader-update.zip")
            with zipfile.ZipFile(archive) as payload:
                self.assertEqual(payload.read("Insight Downloader.exe"), helper.read_bytes())
                self.assertEqual(payload.read("CFORMAMigration/setup.exe"), setup.read_bytes())
            self.assertEqual(
                archive.with_suffix(".zip.sha256").read_text().split(),
                [hashlib.sha256(archive.read_bytes()).hexdigest(), archive.name],
            )

    @unittest.skipUnless(os.name == "nt", "Windows updater process handles")
    def test_wait_for_exit_refuses_running_process(self):
        from app.updater_main import _wait_for_process

        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"]) as child:
            try:
                with self.assertRaises(TimeoutError):
                    _wait_for_process(child.pid, 10)
            finally:
                child.terminate()
                child.wait()
            _wait_for_process(child.pid, 1000)
