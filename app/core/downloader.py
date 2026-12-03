from __future__ import annotations

import multiprocessing
import os
import signal
import subprocess
import tempfile
import threading
from itertools import count
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from yt_dlp import YoutubeDL

from app.core.download_job import ProxyMediaError, run_transfer
from app.core.runtime import find_ffmpeg_dir, is_youtube_url


class DownloadCancelled(Exception):
    pass


def _save_file(source: Path, directory: Path) -> Path:
    # Publish a complete file atomically and keep earlier downloads intact.
    for index in count():
        name = source.name if index == 0 else f"{source.stem} ({index}){source.suffix}"
        target = directory / name
        try:
            if os.name == "nt":
                source.rename(target)
            else:
                os.link(source, target)
        except FileExistsError:
            continue
        return target


def _stop_transfer(process: multiprocessing.Process) -> None:
    if not process.is_alive():
        return
    # yt-dlp can be waiting on QuickJS, FFmpeg or a blocked socket. Stop only
    # this job and its children before releasing their temporary directory.
    if os.name == "nt":
        taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
        subprocess.run(
            [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.is_alive():
        process.kill()
    process.join()


class DownloadWorker(QThread):
    progress = Signal(dict)
    status = Signal(str)
    succeeded = Signal(str)
    failed = Signal(str)
    proxy_failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self, *, url: str, output_dir: Path, mode: str, height: int | None = None,
        audio_quality: str | None = None, media_info: dict | None = None,
        direct_connection: bool = False, parent=None,
    ) -> None:
        super().__init__(parent)
        self.url = url
        self.output_dir = output_dir
        self.mode = mode
        self.height = height
        self.audio_quality = audio_quality
        self.media_info = media_info
        self.direct_connection = direct_connection
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            self.status.emit("Запускаем загрузку…")
            ffmpeg = find_ffmpeg_dir()
            if ffmpeg is None:
                raise RuntimeError("FFmpeg не найден.")
            self.output_dir.mkdir(parents=True, exist_ok=True)
            analyzed = None
            if (not self.direct_connection and self.media_info and is_youtube_url(self.url)
                    and not self.media_info.get("is_live")):
                # Caption manifests can be much larger than the selected media metadata.
                info = {k: v for k, v in self.media_info.items() if k not in {"automatic_captions", "subtitles"}}
                analyzed = YoutubeDL.sanitize_info(info, remove_private_keys=True)
            with tempfile.TemporaryDirectory(prefix=".cforma-", dir=self.output_dir) as directory:
                filename = self._transfer(directory, ffmpeg, analyzed)
                if self._cancel_event.is_set():
                    raise DownloadCancelled()
                self.status.emit("Сохраняем файл…")
                target = _save_file(Path(directory) / filename, self.output_dir)
            self.succeeded.emit(str(target))
        except DownloadCancelled:
            self.cancelled.emit()
        except ProxyMediaError as exc:
            self.proxy_failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(str(exc))

    def _transfer(self, directory: str, ffmpeg: Path, analyzed: dict | None) -> str:
        context = multiprocessing.get_context("spawn")
        reader, writer = context.Pipe(duplex=False)
        process = context.Process(
            target=run_transfer,
            args=(writer, directory, ffmpeg, self.url, self.mode, self.height, self.audio_quality,
                  analyzed, self.direct_connection),
        )
        with reader, writer:
            if self._cancel_event.is_set():
                raise DownloadCancelled()
            process.start()
            writer.close()
            try:
                while not self._cancel_event.is_set():
                    if not reader.poll(0.1):
                        continue
                    kind, value = reader.recv()
                    if kind == "progress":
                        self.progress.emit(value)
                    elif kind == "status":
                        self.status.emit(value)
                    elif kind == "error":
                        raise RuntimeError(value)
                    elif kind == "proxy_error":
                        raise ProxyMediaError(value)
                    elif kind == "file":
                        process.join()
                        return value
                raise DownloadCancelled()
            except EOFError as exc:
                raise RuntimeError("Процесс загрузки неожиданно завершился.") from exc
            finally:
                _stop_transfer(process)
                process.close()
