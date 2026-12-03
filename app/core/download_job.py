"""Run one transfer in a child process so cancellation also interrupts blocked I/O."""
from __future__ import annotations

import os
import re
import subprocess
import time
from multiprocessing.connection import Connection
from pathlib import Path

from yt_dlp.utils import DownloadError

from app.core.network import MediaYoutubeDL
from app.core.yt_options import common_options, friendly_error


def _video_format(height: int | None) -> str:
    limit = f"[height<={height}]" if height else ""
    return (
        f"bestvideo{limit}[ext=mp4]+bestaudio[ext=m4a]/"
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
                 height: int | None, quality: str | None, analyzed: dict | None) -> None:
    if os.name != "nt":
        os.setsid()
    last_progress = 0.0

    def progress(data: dict) -> None:
        nonlocal last_progress
        if data.get("status") == "finished":
            channel.send(("status", "Обрабатываем файл…"))
        elif data.get("status") == "downloading" and time.monotonic() - last_progress >= 0.1:
            last_progress = time.monotonic()
            channel.send(("progress", {
                "downloaded": data.get("downloaded_bytes"),
                "total": data.get("total_bytes") or data.get("total_bytes_estimate"),
                "speed": data.get("speed"), "eta": data.get("eta"),
            }))

    try:
        options = common_options(url)
        audio = mode in {"mp3", "wav"}
        options.update({
            "format": "bestaudio/best" if audio else _video_format(height),
            "merge_output_format": "mp4",
            "outtmpl": str(Path(directory) / "%(title).180B [%(id)s].%(ext)s"),
            "windowsfilenames": True, "ffmpeg_location": str(ffmpeg_dir),
            "progress_hooks": [progress], "noprogress": True,
        })
        with MediaYoutubeDL(options) as ydl:
            info = None
            if analyzed:
                try:
                    info = ydl.process_ie_result(analyzed, download=True)
                except DownloadError as exc:
                    # Signed stream URLs can expire between analysis and download.
                    if not re.search(r"HTTP Error (403|404|410)\b", str(exc)):
                        raise
                    channel.send(("status", "Обновляем ссылку на поток…"))
            if info is None:
                info = ydl.extract_info(url, download=True)
            selected = info.get("requested_downloads") or [{}]
            source = Path(selected[0].get("filepath") or ydl.prepare_filename(info))
        if audio:
            channel.send(("status", "Конвертируем аудио…"))
            source = _encode_audio(source, ffmpeg_dir, mode, quality)
        if not source.is_file():
            raise FileNotFoundError("Не удалось найти обработанный файл.")
        channel.send(("file", source.name))
    except Exception as exc:
        channel.send(("error", friendly_error(str(exc))))
    finally:
        channel.close()
