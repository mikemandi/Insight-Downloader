"""Verify the Windows packages used by both generations of the updater."""

import hashlib
import json
import sys
from pathlib import Path
from zipfile import ZipFile


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_release(directory: Path, version: str, repository: str | None = None) -> None:
    for name in ("InsightDownloader-update.zip", "CFORMA-update.zip", "CFORMAMediaRuntime.7z"):
        checksum = (directory / (name + ".sha256")).read_text(encoding="ascii").split()
        if checksum != [file_hash(directory / name), name]:
            raise ValueError(f"Incorrect checksum for {name}")

    installer = directory / f"CFORMASetup-v{version}.exe"
    with ZipFile(directory / "CFORMA-update.zip") as current, ZipFile(directory / "InsightDownloader-update.zip") as legacy:
        for archive in (current, legacy):
            damaged = archive.testzip()
            if damaged:
                raise ValueError(f"Damaged update entry: {damaged}")
        # PowerShell's Compress-Archive can use either separator on Windows.
        names = {name.replace("\\", "/"): name for name in current.namelist()}
        for required in ("CFORMA.exe", "CFORMAUpdater.exe", "update_config.json", "bin/qjs.exe"):
            if required not in names:
                raise ValueError(f"Missing from CFORMA-update.zip: {required}")
        config = json.loads(current.read(names["update_config.json"]).decode("utf-8-sig"))
        if config.get("channel") != "stable" or not config.get("repository"):
            raise ValueError("The packaged update channel is not configured")
        if repository and config["repository"].casefold() != repository.casefold():
            raise ValueError(f"The packaged updater points to {config['repository']}, expected {repository}")
        if legacy.read("Insight Downloader.exe") != current.read(names["CFORMAUpdater.exe"]):
            raise ValueError("Legacy update contains a different migration helper")
        with legacy.open("CFORMAMigration/setup.exe") as embedded:
            if hashlib.file_digest(embedded, "sha256").hexdigest() != file_hash(installer):
                raise ValueError("Legacy update contains a different installer")


if __name__ == "__main__":
    verify_release(Path(sys.argv[1]), *sys.argv[2:])
