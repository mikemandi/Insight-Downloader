"""Package the installer for clients that restart Insight Downloader.exe."""

import hashlib
import sys
import zipfile
from pathlib import Path


def package_legacy_update(installer: Path, updater: Path, release_dir: Path) -> Path:
    archive = release_dir / "InsightDownloader-update.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as bundle:
        bundle.write(installer, "CFORMAMigration/setup.exe")
        bundle.write(updater, "Insight Downloader.exe")
    with archive.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{checksum}  {archive.name}\n", encoding="ascii")
    return archive


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: package_legacy_update.py SETUP_EXE UPDATER_EXE RELEASE_DIR")
    print(package_legacy_update(*(Path(arg) for arg in sys.argv[1:])))
