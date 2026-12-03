"""Run one transfer in a child process so cancellation also interrupts blocked I/O."""
from __future__ import annotations

import math
import os
import re
import subprocess
import time
from multiprocessing.connection import Connection
from pathlib import Path

from yt_dlp.networking.exceptions import TransportError
from yt_dlp.utils import DownloadError
from yt_dlp.utils.networking import clean_proxies, select_proxy

from app.core.network import MediaYoutubeDL
from app.core.runtime import is_youtube_url
from app.core.yt_options import common_options, connection_interruption, friendly_error


class ProxyMediaError(Exception):
    """A YouTube media request timed out or disconnected on the active HTTP proxy."""


class TransferYoutubeDL(MediaYoutubeDL):
    def __init__(self, options: dict, channel: Connection, *, auto_init: bool, offer_direct_retry: bool):
        self.channel = channel
        self._track = "Скачиваем файл"
        self._last_sample = 0.0
        self._waiting_for_site = False
        self._offer_direct_retry = offer_direct_retry
        self._media_transfer_active = False
        self._received_bytes = False
        self._last_request = None
        super().__init__(options, auto_init=auto_init)
        self.add_progress_hook(self._on_progress)
        self.add_postprocessor_hook(self._on_postprocess)

    def dl(self, name, info, subtitle=False, test=False):
        # yt-dlp opens separate downloads for adaptive video and audio tracks.
        if info.get("vcodec") == "none":
            self._track = "Скачиваем аудиодорожку"
        elif info.get("acodec") == "none":
            self._track = "Скачиваем видеодорожку"
        elif info.get("vcodec") or info.get("requested_formats"):
            self._track = "Скачиваем видео"
        else:
            self._track = "Скачиваем файл"
        self._last_sample = 0.0
        self._waiting_for_site = False
        self._last_request = None
        self.channel.send(("status", "Проверяем доступность потока…" if test else "Подключаемся к медиасерверу…"))
        self._media_transfer_active = not (test or subtitle)
        try:
            return super().dl(name, info, subtitle=subtitle, test=test)
        except (DownloadError, TransportError) as exc:
            message = str(exc)
            if isinstance(exc, TransportError) or "[download] Got error:" in message:
                self._check_proxy_interruption(message)
            raise
        finally:
            self._media_transfer_active = False

    def _check_proxy_interruption(self, message: str) -> None:
        if (not self._offer_direct_retry or not self._media_transfer_active
                or not connection_interruption(message) or re.search(r"HTTP Error \d{3}\b", message)):
            return
        # A media CDN can have different NO_PROXY rules from youtube.com.
        req = self._last_request
        url = req if isinstance(req, str) else getattr(req, "url", None)
        if not url:
            return
        proxies = (getattr(req, "proxies", None) or self.proxies).copy()
        clean_proxies(proxies, {})
        proxy = select_proxy(url, proxies)
        if proxy and proxy.lower().startswith(("http://", "https://")):
            raise ProxyMediaError("Не удалось получить данные с медиасервера YouTube через прокси.")

    def to_screen(self, message, *args, **kwargs):
        # The downloader exposes site-mandated waits and retry attempts only as log events.
        if message.startswith("[download] Sleeping ") and "as required by the site" in message:
            match = re.match(r"\[download\] Sleeping ([\d.]+) seconds", message)
            if match:
                self._waiting_for_site = True
                seconds = math.ceil(float(match[1]))
                self.channel.send(("status", f"Источник запросил паузу · {seconds} с"))
        elif message.startswith("[download] Got error: "):
            retry = re.search(r"Retrying[^\n]*?\((\d+)/(\d+)\)", message)
            if retry:
                # A server may return headers and then stall before the first byte.
                if not self._received_bytes:
                    self._check_proxy_interruption(message)
                self.channel.send(("status", f"Повторяем подключение · {retry[1]} из {retry[2]}"))
        elif message.startswith("[download] Destination: "):
            self._waiting_for_site = False
            self.channel.send(("status", self._track))
        return super().to_screen(message, *args, **kwargs)

    def urlopen(self, req):
        self._last_request = req
        if self._waiting_for_site:
            self._waiting_for_site = False
            self.channel.send(("status", "Подключаемся к медиасерверу…"))
        try:
            return super().urlopen(req)
        except TransportError as exc:
            if not self._received_bytes:
                self._check_proxy_interruption(str(exc))
            raise

    def _on_progress(self, data: dict) -> None:
        if data.get("downloaded_bytes"):
            self._received_bytes = True
        status = data.get("status")
        now = time.monotonic()
        if status != "finished" and (status != "downloading" or now - self._last_sample < 0.1):
            return
        self._last_sample = now
        total = data.get("total_bytes")
        self.channel.send(("progress", {
            "title": self._track, "downloaded": data.get("downloaded_bytes"),
            "total": total or data.get("total_bytes_estimate"),
            "total_estimated": not total and bool(data.get("total_bytes_estimate")),
            "speed": data.get("speed"), "eta": data.get("eta"),
        }))

    def _on_postprocess(self, data: dict) -> None:
        if data.get("status") != "started":
            return
        processor = data.get("postprocessor", "")
        if processor == "Merger":
            self.channel.send(("status", "Объединяем видео и звук…"))
        elif processor.startswith("Fixup") or processor == "VideoRemuxer":
            self.channel.send(("status", "Подготавливаем медиаконтейнер…"))


def _video_format(height: int | None, *, youtube: bool = False) -> str:
    limit = f"[height<={height}]" if height else ""
    preferred_container = "" if youtube else "[ext=mp4]"
    return (
        f"bestvideo{limit}{preferred_container}+bestaudio[ext=m4a]/"
        f"bestvideo{limit}+bestaudio/best{limit}/best"
    )


def _encode_audio(source: Path, ffmpeg_dir: Path, mode: str, quality: str | None) -> Path:
    ffmpeg = ffmpeg_dir / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    if mode == "mp3":
        bitrate = quality if quality in {"320", "256", "192", "128"} else "320"
        codec = ["-map_metadata", "0", "-c:a", "libmp3lame", "-b:a", f"{bitrate}k"]
    else:
        presets = {
            "48k24": ["-c:a", "pcm_s24le", "-ar", "48000"],
            "48k16": ["-c:a", "pcm_s16le", "-ar", "48000"],
            "44k16": ["-c:a", "pcm_s16le", "-ar", "44100"],
        }
        codec = presets.get(quality, ["-c:a", "pcm_s16le"])
    encoded = source.with_name(f".cforma-encoded.{mode}")
    result = subprocess.run(
        [str(ffmpeg), "-nostdin", "-loglevel", "error", "-y", "-i", str(source), "-vn", *codec, str(encoded)],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-1200:] or "FFmpeg завершился с ошибкой.")
    return encoded.replace(source.with_suffix(f".{mode}"))


def run_transfer(channel: Connection, directory: str, ffmpeg_dir: Path, url: str, mode: str,
                 height: int | None, quality: str | None, analyzed: dict | None,
                 direct_connection: bool = False) -> None:
    if os.name != "nt":
        os.setsid()
    try:
        options = common_options(url)
        if direct_connection:
            # Signed media links may be tied to the IP used for extraction.
            analyzed = None
            options["proxy"] = ""
            # FFmpeg can handle live HLS inputs and reads http_proxy independently.
            options["external_downloader_args"] = {"ffmpeg_i": ["-http_proxy", ""]}
            channel.send(("status", "Получаем потоки напрямую…"))
        else:
            channel.send(("status", "Выбираем поток из предпросмотра…" if analyzed else "Получаем доступные потоки…"))
        audio = mode in {"mp3", "wav"}
        youtube = is_youtube_url(url)
        if youtube:
            # Retain resolution, frame rate, dynamic range and audio fidelity before
            # choosing a direct media file over an equivalent segmented stream.
            options["format_sort"] = ["res", "fps", "hdr:12", "lang", "channels", "abr", "proto", "vext"]
        options.update({
            "format": "bestaudio/best" if audio else _video_format(height, youtube=youtube),
            "merge_output_format": "mp4",
            "outtmpl": str(Path(directory) / "%(title).180B [%(id)s].%(ext)s"),
            "windowsfilenames": True, "ffmpeg_location": str(ffmpeg_dir),
            "noprogress": True, "socket_timeout": 12, "retries": 2, "fragment_retries": 2,
            "skip_unavailable_fragments": False,
        })
        with TransferYoutubeDL(options, channel, auto_init=not analyzed,
                               offer_direct_retry=youtube and not direct_connection) as ydl:
            info = None
            if analyzed:
                try:
                    info = ydl.process_ie_result(analyzed, download=True)
                except DownloadError as exc:
                    # Signed stream URLs can expire between analysis and download.
                    if not re.search(r"HTTP Error (403|404|410)\b", str(exc)):
                        raise
                    channel.send(("status", "Обновляем ссылку на поток…"))
                    ydl.add_default_info_extractors()
            if info is None:
                info = ydl.extract_info(url, download=True)
            selected = info.get("requested_downloads") or [{}]
            source = Path(selected[0].get("filepath") or ydl.prepare_filename(info))
        if audio:
            channel.send(("status", f"Конвертируем в {mode.upper()}…"))
            source = _encode_audio(source, ffmpeg_dir, mode, quality)
        if not source.is_file():
            raise FileNotFoundError("Не удалось найти обработанный файл.")
        channel.send(("file", source.name))
    except ProxyMediaError as exc:
        channel.send(("proxy_error", str(exc)))
    except Exception as exc:
        channel.send(("error", friendly_error(str(exc))))
    finally:
        channel.close()
