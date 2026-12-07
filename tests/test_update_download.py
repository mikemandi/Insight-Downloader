import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core.update_service import UpdateDownloadWorker, UpdateInfo


class UpdateDownloadTests(unittest.TestCase):
    def download(self, directory, body, expected):
        info = UpdateInfo("0.8.3", "v0.8.3", "", "", "", "https://example.org/update.zip",
                          len(expected), hashlib.sha256(expected).hexdigest())
        worker = UpdateDownloadWorker(info)
        saved, errors = [], []
        worker.succeeded.connect(saved.append)
        worker.failed.connect(errors.append)
        response = io.BytesIO(body)
        response.headers = {"Content-Length": str(len(body))}
        with patch("tempfile.gettempdir", return_value=directory), patch("urllib.request.urlopen", return_value=response):
            worker.run()
        return saved, errors

    def test_damaged_or_short_update_does_not_replace_verified_download(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = b"verified release"
            saved, errors = self.download(directory, payload, payload)
            self.assertFalse(errors)
            archive = Path(saved[0])
            for bad in (payload[:-1], b"X" * len(payload)):
                saved, errors = self.download(directory, bad, payload)
                self.assertFalse(saved)
                self.assertTrue(errors)
                self.assertEqual(list(archive.parent.iterdir()), [archive])
                self.assertEqual(archive.read_bytes(), payload)
            saved, errors = self.download(directory, payload, payload)
            self.assertFalse(errors)
            self.assertNotEqual(Path(saved[0]), archive)
