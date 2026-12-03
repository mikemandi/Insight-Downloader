import os
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from app.core.download_job import ProxyMediaError, TransferYoutubeDL, run_transfer
from app.core.network import MediaYoutubeDL


class TransferStageTests(unittest.TestCase):
    def setUp(self):
        self.payload = b"media" * 2048
        self.requests = []
        requests, payload = self.requests, self.payload

        class MediaServer(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                if self.path == "/stream.m3u8":
                    manifest = (b"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXT-X-VERSION:3\n"
                                b"#EXTINF:1,\n0.ts\n#EXTINF:1,\n1.ts\n#EXTINF:1,\n2.ts\n#EXT-X-ENDLIST\n")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                    self.send_header("Content-Length", str(len(manifest)))
                    self.end_headers()
                    self.wfile.write(manifest)
                    return
                if self.path == "/1.ts":
                    self.send_error(404)
                    return
                if self.path == "http://media.invalid/restricted.mp4":
                    self.send_error(407)
                    return
                if self.path in {"http://media.invalid/slow.mp4", "http://media.invalid/stalled-body.mp4"}:
                    if self.path.endswith("/stalled-body.mp4"):
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(payload)))
                        self.end_headers()
                    time.sleep(2)
                    return
                if self.path in {"http://media.invalid/test.mp4", "/reset.mp4"}:
                    self.connection.shutdown(socket.SHUT_RDWR)
                    self.close_connection = True
                    return
                if self.path == "/expired.mp4":
                    self.send_error(403)
                    return
                if self.path == "/retry.mp4" and requests.count(self.path) == 1:
                    self.send_error(503)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), MediaServer)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def transfer(self, path, **extra):
        channel = Mock()
        info = {
            "id": "test", "title": "Media", "extractor": "generic", "extractor_key": "Generic",
            "formats": [{"format_id": "combined", "url": self.base + path, "ext": "mp4",
                         "vcodec": "h264", "acodec": "aac", **extra}],
        }
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"NO_PROXY": "127.0.0.1"}):
            with patch("os.setsid", create=True):
                run_transfer(channel, folder, Path(folder), self.base + "/fresh.mp4", "video", None, None, info)
            events = [call.args[0] for call in channel.send.call_args_list]
            self.assertEqual(events[-1][0], "file", events)
            self.assertEqual((Path(folder) / events[-1][1]).read_bytes(), self.payload)
        return events

    def test_cached_download_reports_site_wait_retry_and_actual_bytes(self):
        with patch.object(MediaYoutubeDL, "add_default_info_extractors",
                          side_effect=AssertionError("Unnecessary re-analysis")):
            events = self.transfer("/retry.mp4", available_at=int(time.time()) + 2)
        statuses = [value for kind, value in events if kind == "status"]
        sample = next(value for kind, value in reversed(events) if kind == "progress")
        wait = next(i for i, status in enumerate(statuses) if "паузу" in status)
        self.assertIn("Подключаемся к медиасерверу…", statuses[wait + 1:])
        self.assertIn("Повторяем подключение · 1 из 2", statuses)
        self.assertEqual(sample["title"], "Скачиваем видео")
        self.assertEqual(sample["downloaded"], len(self.payload))
        self.assertEqual(sample["total"], len(self.payload))
        self.assertFalse(sample["total_estimated"])

    def test_expired_cached_link_refreshes_via_extractor(self):
        events = self.transfer("/expired.mp4")
        self.assertIn(("status", "Обновляем ссылку на поток…"), events)
        self.assertEqual(self.requests[0], "/expired.mp4")
        self.assertIn("/fresh.mp4", self.requests)

    def test_missing_middle_hls_fragment_fails_instead_of_publishing(self):
        channel = Mock()
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"NO_PROXY": "127.0.0.1"}), \
                patch("os.setsid", create=True):
            run_transfer(channel, folder, Path(folder), self.base + "/stream.m3u8", "video", None, None, None)
            events = [call.args[0] for call in channel.send.call_args_list]
        self.assertIn("/0.ts", self.requests)
        self.assertIn("/1.ts", self.requests)
        self.assertNotIn("/2.ts", self.requests)
        self.assertEqual([kind for kind, _ in events if kind not in {"progress", "status"}], ["error"])

    def test_scoped_direct_retry_reextracts_on_a_direct_connection(self):
        channel = Mock()
        proxy = "http://127.0.0.1:1"
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "http_proxy": proxy, "https_proxy": proxy, "no_proxy": "other.invalid",
        }), patch("os.setsid", create=True):
            run_transfer(channel, folder, Path(folder), self.base + "/fresh.mp4", "video", None, None,
                         {"url": self.base + "/expired.mp4"}, direct_connection=True)
            events = [call.args[0] for call in channel.send.call_args_list]
            self.assertEqual(events[-1][0], "file", events)
            self.assertEqual((Path(folder) / events[-1][1]).read_bytes(), self.payload)
            self.assertEqual(os.environ["http_proxy"], proxy)
        self.assertIn("/fresh.mp4", self.requests)
        self.assertNotIn("/expired.mp4", self.requests)

    def test_only_youtube_proxy_media_reset_offers_direct_retry(self):
        channel = Mock()
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "http_proxy": self.base, "https_proxy": self.base, "no_proxy": "other.invalid",
        }), patch("os.setsid", create=True):
            youtube = "https://www.youtube.com/watch?v=abcdefghijk"
            for page, media, bypass, terminal in (
                (youtube, "http://media.invalid/test.mp4", "other.invalid", "proxy_error"),
                ("https://other.invalid/demo", "http://media.invalid/test.mp4", "other.invalid", "error"),
                (youtube, self.base + "/reset.mp4", "127.0.0.1", "error"),
                (youtube, "http://media.invalid/restricted.mp4", "other.invalid", "error"),
            ):
                channel.reset_mock()
                os.environ["no_proxy"] = bypass
                info = {"url": media, "id": "test", "title": "Media", "ext": "mp4",
                        "extractor": "generic", "extractor_key": "Generic", "vcodec": "h264", "acodec": "aac"}
                run_transfer(channel, folder, Path(folder), page, "video", None, None, info)
                events = [call.args[0] for call in channel.send.call_args_list]
                self.assertEqual([kind for kind, _ in events if kind not in {"progress", "status"}], [terminal])
        self.assertEqual(self.requests.count("http://media.invalid/test.mp4"), 4)
        self.assertIn("/reset.mp4", self.requests)

    def test_proxy_timeout_prompts_after_one_attempt_and_preserves_partial_transfer_retries(self):
        opts = {"quiet": True, "noprogress": True, "proxy": self.base, "socket_timeout": 0.2, "retries": 2}
        channel = Mock()
        info = {"url": "http://media.invalid/slow.mp4", "ext": "mp4", "protocol": "http"}
        with tempfile.TemporaryDirectory() as folder, TransferYoutubeDL(
            opts, channel, auto_init=False, offer_direct_retry=True,
        ) as ydl:
            target = str(Path(folder) / "media.mp4")
            with self.assertRaises(ProxyMediaError):
                ydl.dl(target, info)
            self.assertEqual(self.requests, [info["url"]])
            body_url = "http://media.invalid/stalled-body.mp4"
            with self.assertRaises(ProxyMediaError):
                ydl.dl(target, {**info, "url": body_url})
            self.assertEqual(self.requests, [info["url"], body_url])
            self.assertFalse(any("Повторяем" in str(call) for call in channel.send.call_args_list))

            # First track completes, then the second track's server stalls.
            ydl.dl(target, {**info, "url": "http://media.invalid/ok.mp4"})
            with self.assertRaises(ProxyMediaError):
                ydl.dl(str(Path(folder) / "audio.m4a"), info)
            self.assertEqual(self.requests[2:], ["http://media.invalid/ok.mp4"] + [info["url"]] * 3)
