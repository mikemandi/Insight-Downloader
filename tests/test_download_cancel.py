import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt

from app.core.downloader import DownloadWorker, _save_file


class DownloadLifecycleTests(unittest.TestCase):
    def test_existing_file_survives_repeat_download(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)
            (dest / "track.mp3").write_bytes(b"first")
            stage = dest / "stage"
            stage.mkdir()
            source = stage / "track.mp3"
            source.write_bytes(b"second")
            saved = _save_file(source, dest)
            self.assertEqual(saved.name, "track (1).mp3")
            self.assertEqual(saved.read_bytes(), b"second")
            self.assertEqual((dest / "track.mp3").read_bytes(), b"first")

    def test_cancel_during_blocked_request_removes_partial_files(self):
        connected = threading.Event()
        release_server = threading.Event()

        class Stall(BaseHTTPRequestHandler):
            def do_GET(self):
                connected.set()
                release_server.wait(20)

        with ThreadingHTTPServer(("127.0.0.1", 0), Stall) as server, tempfile.TemporaryDirectory() as folder:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            dest = Path(folder)
            worker = DownloadWorker(url=f"http://127.0.0.1:{server.server_port}/track.mp4",
                                    output_dir=dest, mode="video")
            cancelled = threading.Event()
            errors = []
            worker.cancelled.connect(cancelled.set, Qt.DirectConnection)
            worker.failed.connect(errors.append, Qt.DirectConnection)
            thread = threading.Thread(target=worker.run)
            try:
                with patch("app.core.downloader.find_ffmpeg_dir", return_value=dest), patch.dict(
                    os.environ, {"NO_PROXY": "127.0.0.1"}
                ):
                    thread.start()
                    self.assertTrue(connected.wait(15), errors)
                    worker.cancel()
                    thread.join(5)
                    self.assertFalse(thread.is_alive())
                self.assertTrue(cancelled.is_set())
                self.assertEqual(list(dest.iterdir()), [])
            finally:
                release_server.set()
                worker.cancel()
                thread.join(10)
                server.shutdown()
