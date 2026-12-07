from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from app.core.runtime import app_base_dir


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def updater_path() -> Path:
    return app_base_dir() / "CFORMAUpdater.exe"


def can_self_update() -> bool:
    return is_frozen() and os.name == "nt" and updater_path().is_file()


def launch_self_update(archive: str | Path, version: str) -> None:
    if not can_self_update():
        raise RuntimeError("Самообновление доступно только в установленной Windows-сборке.")

    archive = Path(archive).resolve()
    if not archive.is_file():
        raise RuntimeError("Архив обновления не найден.")

    target_dir = app_base_dir().resolve()
    try:
        with tempfile.TemporaryFile(dir=target_dir):
            pass
    except PermissionError as exc:
        raise RuntimeError(
            "Для записи в папку приложения нужны права администратора. "
            "Запустите установщик CFORMA для обновления этой копии."
        ) from exc

    source_updater = updater_path()
    temp_root = Path(tempfile.gettempdir()) / "CFORMAUpdater" / str(uuid.uuid4())
    temp_root.mkdir(parents=True, exist_ok=True)
    temp_updater = temp_root / "CFORMAUpdater.exe"

    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

    try:
        shutil.copy2(source_updater, temp_updater)
        subprocess.Popen(
            [
                str(temp_updater),
                "--pid", str(os.getpid()),
                "--archive", str(archive),
                "--target", str(target_dir),
                "--exe", "CFORMA.exe",
                "--version", version,
            ],
            cwd=str(temp_root),
            env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
            close_fds=True,
            creationflags=creationflags,
        )
    except OSError:
        shutil.rmtree(temp_root, ignore_errors=True)
        raise
