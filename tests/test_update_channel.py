import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from app.config import UPDATE_ASSET_NAME, UPDATE_REPOSITORY, UPDATE_REPOSITORY_ID
from app.core import update_service as service


class ReleaseChannelTests(unittest.TestCase):
    def test_installed_channel_migrates_and_respects_custom_repository(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(service, "app_base_dir", return_value=Path(folder)):
            config = Path(folder, "update_config.json")
            for source, expected in (("mikemandi/Insight-Downloader", UPDATE_REPOSITORY),
                                     ("MIKEMANDI/cforma", UPDATE_REPOSITORY),
                                     ("other/fork", "other/fork")):
                config.write_text(json.dumps({"repository": source}), encoding="utf-8-sig")
                self.assertEqual(service.configured_repository(), expected)
            config.write_text("{", encoding="utf-8")
            self.assertEqual(service.configured_repository(), UPDATE_REPOSITORY)

    def test_repository_id_and_digest(self):
        digest = "8a" * 32
        payload = {"tag_name": "v1.1.0", "assets": [{"name": UPDATE_ASSET_NAME, "digest": "sha256:" + digest,
                                                      "browser_download_url": "https://example.org/cforma.zip"}]}
        with patch.object(service, "__version__", "1.0.0"), patch.object(service, "configured_repository", return_value=UPDATE_REPOSITORY), \
                patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())) as fetch:
            info = service.fetch_latest_update()
            self.assertEqual(info.sha256, digest)
            self.assertEqual(fetch.call_args.args[0].full_url,
                             f"https://api.github.com/repositories/{UPDATE_REPOSITORY_ID}/releases/latest")

    def test_quota_fallback_uses_public_tag_and_requires_valid_checksum(self):
        latest_page = f"https://github.com/{UPDATE_REPOSITORY}/releases/latest"
        digest = "cd" * 32
        for checksum in (digest, "broken"):
            calls = []

            def open_url(request, **kwargs):
                calls.append((request.get_method(), request.full_url))
                if request.full_url.startswith("https://api.github.com/"):
                    raise HTTPError(request.full_url, 403, "quota", {}, None)
                if request.full_url == latest_page:
                    page = io.BytesIO()
                    page.geturl = lambda: latest_page.replace("/latest", "/tag/v1.2.3")
                    return page
                return io.BytesIO(f"{checksum}  {UPDATE_ASSET_NAME}\n".encode())

            with self.subTest(checksum=checksum), patch.object(service, "configured_repository", return_value=UPDATE_REPOSITORY), \
                    patch.object(service, "__version__", "1.0.0"), patch("urllib.request.urlopen", side_effect=open_url):
                if checksum == digest:
                    info = service.fetch_latest_update()
                    self.assertEqual((info.tag, info.sha256), ("v1.2.3", digest))
                    self.assertEqual(calls[-1], ("GET", info.download_url + ".sha256"))
                else:
                    with self.assertRaisesRegex(service.UpdateError, "контрольную сумму"):
                        service.fetch_latest_update()
                self.assertEqual(calls[1], ("HEAD", latest_page))

    def test_offline_and_release_selection(self):
        with patch("urllib.request.urlopen", side_effect=URLError("offline")):
            with self.assertRaisesRegex(service.UpdateError, "проверить обновления"):
                service.fetch_latest_update()
        for release in ({"tag_name": "v1.0.0"}, {"tag_name": "v0.9.0"},
                        {"tag_name": "v2.0.0", "prerelease": True}, {"tag_name": "v2.0.0", "draft": True}):
            with patch.object(service, "_latest_release", return_value=release), patch.object(service, "__version__", "1.0.0"):
                self.assertIsNone(service.fetch_latest_update())
