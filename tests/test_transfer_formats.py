import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app.core.download_job import TransferYoutubeDL, run_transfer


class TransferFormatTests(unittest.TestCase):
    @staticmethod
    def video(fmt, height, *, fps=30, hdr="SDR", hls=False):
        return {
            "format_id": fmt, "url": f"https://media.invalid/{fmt}", "height": height,
            "fps": fps, "dynamic_range": hdr, "vcodec": "vp9", "acodec": "none", "ext": "mp4",
            "protocol": "m3u8_native" if hls else "https", "source_preference": 99 if hls else -1,
        }

    def select(self, videos, height=None, mode="video", youtube=True, hls_audio_only=False):
        url = "https://www.youtube.com/watch?v=abcdefghijk" if youtube else "https://other.invalid/demo"
        audio = {"format_id": "audio-hls", "url": "https://media.invalid/audio.m3u8", "ext": "m4a",
                 "protocol": "m3u8_native", "vcodec": "none", "acodec": "aac", "abr": 128, "source_preference": 99}
        formats = [*videos, audio]
        if not hls_audio_only:
            formats.append({**audio, "format_id": "audio-http", "protocol": "https", "source_preference": -1})
        info = {"id": "test", "title": "Media", "extractor": "generic", "extractor_key": "Generic",
                "formats": formats, "_format_sort_fields": ("quality", "res", "fps", "hdr:12", "source", "proto")}
        process_result = TransferYoutubeDL.process_ie_result
        selected = []
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "media.mp4"
            output.touch()

            def preview(ydl, metadata, download):
                selected.append(process_result(ydl, metadata, download=False)["format_id"])
                self.assertFalse(ydl.params["skip_unavailable_fragments"])
                return {"requested_downloads": [{"filepath": str(output)}]}

            channel = Mock()
            with patch.object(TransferYoutubeDL, "process_ie_result", preview), patch("os.setsid", create=True), \
                    patch("app.core.download_job._encode_audio", return_value=output):
                run_transfer(channel, folder, Path(folder), url, mode, height, None, info)
            self.assertEqual(channel.send.call_args_list[-1].args[0][0], "file")
        return selected[0]

    def test_equal_video_and_audio_prefer_direct_only_on_youtube(self):
        streams = [self.video("direct", 1080), self.video("premium", 1080, hls=True)]
        self.assertEqual(self.select(streams), "direct+audio-http")
        self.assertEqual(self.select(streams, mode="mp3"), "audio-http")
        self.assertEqual(self.select(streams, youtube=False), "premium+audio-hls")
        webm = {**self.video("direct-webm", 1080), "ext": "webm"}
        self.assertEqual(self.select([webm, streams[1]]), "direct-webm+audio-http")
        self.assertEqual(self.select([webm, self.video("lower-mp4", 720)]), "direct-webm+audio-http")

    def test_quality_limit_and_higher_resolution_fps_hdr_take_priority(self):
        direct = self.video("direct", 1080)
        higher = self.video("higher", 1440, hls=True)
        self.assertEqual(self.select([direct, higher]), "higher+audio-http")
        self.assertEqual(self.select([direct, higher], height=1080), "direct+audio-http")
        for better in (self.video("better", 1080, fps=60, hls=True),
                       self.video("better", 1080, hdr="HDR10", hls=True)):
            self.assertEqual(self.select([direct, better]), "better+audio-http")
        self.assertEqual(self.select([higher], hls_audio_only=True), "higher+audio-hls")
