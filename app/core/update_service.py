from __future__ import annotations

import hashlib
import json
import re
import tempfile
import urllib.request
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urlsplit

from packaging.version import InvalidVersion, Version
from PySide6.QtCore import QThread, Signal

from app import __version__
from app.config import (
    GITHUB_API_VERSION, UPDATE_ASSET_NAME, UPDATE_REPOSITORY,
    UPDATE_REPOSITORY_ID, canonical_repository,
)
from app.core.runtime import app_base_dir


@dataclass(slots=True)
class UpdateInfo:
    version: str
    tag: str
    name: str
    notes: str
    page_url: str
    download_url: str
    size: int
    sha256: str | None


class UpdateError(RuntimeError):
    pass


def configured_repository() -> str:
    external = app_base_dir() / "update_config.json"
    if external.is_file():
        try:
            payload = json.loads(external.read_text(encoding="utf-8-sig"))
            value = str(payload.get("repository") or "").strip()
            if value:
                return canonical_repository(value)
        except Exception:
            pass
    return UPDATE_REPOSITORY.strip()


def updates_configured() -> bool:
    value = configured_repository()
    return bool(value and "/" in value and not value.startswith("CHANGE_ME"))


def _normalize_version(value: str) -> Version:
    return Version(value.strip().lstrip("vV"))


def _latest_release(repository: str) -> dict:
    # The numeric endpoint keeps working across GitHub repository renames.
    api_path = f"repositories/{UPDATE_REPOSITORY_ID}" if repository == UPDATE_REPOSITORY else f"repos/{repository}"
    request = urllib.request.Request(
        f"https://api.github.com/{api_path}/releases/latest",
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
            "User-Agent": f"CFORMA/{__version__}",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            return json.load(response)
    except (OSError, HTTPException, ValueError):
        # Shared IPs can exhaust the anonymous API quota. The public release
        # page and its checksum asset are available independently of that quota.
        pass
    request = urllib.request.Request(
        f"https://github.com/{repository}/releases/latest",
        headers={"User-Agent": f"CFORMA/{__version__}"}, method="HEAD",
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            page = urlsplit(response.geturl())
    except (OSError, HTTPException) as exc:
        raise UpdateError(f"Не удалось проверить обновления: {exc}") from exc
    match = re.fullmatch(r"/([\w.-]+/[\w.-]+)/releases/tag/(v?\d+\.\d+\.\d+)", page.path)
    if page.scheme != "https" or page.netloc != "github.com" or not match:
        raise UpdateError("GitHub не вернул страницу стабильного релиза. Проверьте подключение и повторите попытку.")
    repository, tag = match.groups()
    page_url = f"https://github.com{page.path}"
    base = f"https://github.com/{repository}/releases/download/{tag}"
    return {
        "tag_name": tag, "html_url": page_url, "body": f"[Описание версии {tag} на GitHub]({page_url})",
        "assets": [{"name": name, "browser_download_url": f"{base}/{name}"}
                   for name in (UPDATE_ASSET_NAME, f"{UPDATE_ASSET_NAME}.sha256")],
    }


def fetch_latest_update() -> UpdateInfo | None:
    if not updates_configured():
        return None
    repository = configured_repository()
    payload = _latest_release(repository)
    if payload.get("draft") or payload.get("prerelease"):
        return None
    tag = str(payload.get("tag_name") or "").strip()
    if not tag:
        raise UpdateError("GitHub Release не содержит tag_name.")

    try:
        latest = _normalize_version(tag)
        current = _normalize_version(__version__)
    except InvalidVersion as exc:
        raise UpdateError(f"Некорректная версия релиза: {tag}") from exc

    if latest <= current:
        return None

    asset = next(
        (item for item in payload.get("assets", []) if item.get("name") == UPDATE_ASSET_NAME),
        None,
    )
    if asset is None:
        raise UpdateError(
            f"В релизе {tag} нет файла {UPDATE_ASSET_NAME}. "
            "Соберите update ZIP перед публикацией релиза."
        )

    digest = str(asset.get("digest") or "")
    sha256 = digest[7:] if re.fullmatch(r"sha256:[a-fA-F0-9]{64}", digest) else None

    if not sha256:
        checksum_name = f"{UPDATE_ASSET_NAME}.sha256"
        checksum_asset = next(
            (item for item in payload.get("assets", []) if item.get("name") == checksum_name),
            None,
        )
        if checksum_asset and checksum_asset.get("browser_download_url"):
            try:
                checksum_request = urllib.request.Request(
                    str(checksum_asset["browser_download_url"]),
                    headers={"User-Agent": f"CFORMA/{__version__}"},
                )
                with urllib.request.urlopen(checksum_request, timeout=10) as checksum_response:
                    checksum_text = checksum_response.read(4096).decode("ascii", errors="ignore").strip()
                candidate = checksum_text.split()[0].strip()
                if len(candidate) == 64 and all(ch in "0123456789abcdefABCDEF" for ch in candidate):
                    sha256 = candidate
            except Exception:
                pass
    if repository == UPDATE_REPOSITORY and not sha256:
        raise UpdateError("Не удалось получить контрольную сумму обновления. Повторите проверку позже.")

    return UpdateInfo(
        version=str(latest),
        tag=tag,
        name=str(payload.get("name") or tag),
        notes=str(payload.get("body") or ""),
        page_url=str(payload.get("html_url") or ""),
        download_url=str(asset.get("browser_download_url") or ""),
        size=int(asset.get("size") or 0),
        sha256=sha256,
    )


class UpdateCheckWorker(QThread):
    found = Signal(object)
    up_to_date = Signal()
    failed = Signal(str)

    def run(self) -> None:
        try:
            info = fetch_latest_update()
            if info is None:
                self.up_to_date.emit()
            else:
                self.found.emit(info)
        except Exception as exc:
            self.failed.emit(str(exc))


class UpdateDownloadWorker(QThread):
    progress = Signal(int, int)
    status = Signal(str)
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, info: UpdateInfo, parent=None) -> None:
        super().__init__(parent)
        self.info = info

    def run(self) -> None:
        temp_target = None
        try:
            if not self.info.download_url:
                raise UpdateError("У релиза отсутствует URL файла обновления.")

            update_dir = Path(tempfile.gettempdir()) / "CFORMA" / "updates"
            update_dir.mkdir(parents=True, exist_ok=True)
            request = urllib.request.Request(
                self.info.download_url,
                headers={"User-Agent": f"CFORMA/{__version__}"},
            )

            self.status.emit("Скачиваем обновление…")
            downloaded = 0
            digest = hashlib.sha256()
            with urllib.request.urlopen(request, timeout=30) as response, tempfile.NamedTemporaryFile(
                dir=update_dir, prefix="CFORMA-", suffix=".zip.part", delete=False,
            ) as output:
                temp_target = Path(output.name)
                total = int(response.headers.get("Content-Length") or self.info.size or 0)
                while True:
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
                    digest.update(chunk)
                    downloaded += len(chunk)
                    self.progress.emit(downloaded, total)

            if any(size and downloaded != size for size in (self.info.size, total)):
                raise UpdateError("Пакет обновления получен не полностью. Повторите загрузку.")
            if self.info.sha256:
                self.status.emit("Проверяем целостность…")
                if digest.hexdigest() != self.info.sha256.lower():
                    raise UpdateError("SHA-256 обновления не совпал. Файл удалён.")

            target = temp_target.with_suffix("")
            temp_target.replace(target)
            self.succeeded.emit(str(target))
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            if temp_target is not None:
                temp_target.unlink(missing_ok=True)
