from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
import winreg
from ctypes import wintypes
from pathlib import Path


def _wait_for_process(pid: int, timeout_ms: int = 120_000) -> None:
    if os.name != "nt":
        deadline = time.time() + timeout_ms / 1000
        while time.time() < deadline:
            try:
                os.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.25)
        raise TimeoutError("Приложение ещё работает. Закройте его и повторите обновление.")

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    open_process = kernel32.OpenProcess
    open_process.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    open_process.restype = wintypes.HANDLE
    wait = kernel32.WaitForSingleObject
    wait.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    wait.restype = wintypes.DWORD
    close = kernel32.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL

    handle = open_process(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # ERROR_INVALID_PARAMETER for a PID that has exited
            return
        raise ctypes.WinError(error)
    try:
        result = wait(handle, timeout_ms)
        if result == 258:  # WAIT_TIMEOUT
            raise TimeoutError("Приложение ещё работает. Закройте его и повторите обновление.")
        if result != 0:  # WAIT_OBJECT_0
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        close(handle)


def _safe_extract(archive: Path, destination: Path) -> None:
    destination = destination.resolve()
    with zipfile.ZipFile(archive, "r") as zf:
        for member in zf.infolist():
            target = (destination / member.filename).resolve()
            if destination not in target.parents and target != destination:
                raise RuntimeError(f"Недопустимый путь в ZIP: {member.filename}")
        zf.extractall(destination)


def _copy_payload(staging: Path, target: Path) -> None:
    for item in staging.iterdir():
        destination = target / item.name
        if item.is_dir():
            shutil.copytree(item, destination, dirs_exist_ok=True)
        else:
            shutil.copy2(item, destination)


def _show_error(message: str) -> None:
    try:
        if os.name == "nt":
            ctypes.windll.user32.MessageBoxW(0, message, "CFORMA Updater", 0x10)
    except Exception:
        pass


def _write_log(message: str) -> None:
    try:
        base = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "CFORMA"
        base.mkdir(parents=True, exist_ok=True)
        with (base / "updater.log").open("a", encoding="utf-8") as stream:
            stream.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {message}\n")
    except Exception:
        pass


def _update_uninstall_version(version: str) -> None:
    if os.name != "nt":
        return
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6D327C95-E67D-49D5-8EF9-20A7785D98B6}_is1"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, version)
            parts = version.split(".")
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                winreg.SetValueEx(key, "VersionMajor", 0, winreg.REG_DWORD, int(parts[0]))
                winreg.SetValueEx(key, "VersionMinor", 0, winreg.REG_DWORD, int(parts[1]))
    except OSError:
        pass


def _start_legacy_migration(legacy_exe: Path) -> None:
    """0.7.x always restarts its old executable after unpacking an update."""
    install_dir = legacy_exe.parent
    setup = install_dir / "CFORMAMigration" / "setup.exe"
    if not setup.is_file():
        raise RuntimeError("Установщик CFORMA отсутствует в пакете обновления.")

    # The installer removes the old EXE and shortcuts. Release its file lock
    # by running the rest of the migration from a private temporary directory.
    temp_dir = Path(tempfile.mkdtemp(prefix="CFORMA-migration-"))
    helper = temp_dir / "CFORMAUpdater.exe"
    shutil.copy2(legacy_exe, helper)
    subprocess.Popen(
        [str(helper), "--migrate-legacy", str(install_dir), "--pid", str(os.getppid())],
        cwd=temp_dir,
        env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        close_fds=True,
    )


def _install_legacy_update(install_dir: Path, pid: int) -> None:
    # PyInstaller --onefile keeps the parent bootloader alive until its child
    # exits. Wait for that parent before asking Inno Setup to replace files.
    _wait_for_process(pid)
    setup = install_dir / "CFORMAMigration" / "setup.exe"
    subprocess.run(
        [str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DIR={install_dir}"],
        cwd=install_dir,
        check=True,
    )
    program = install_dir / "CFORMA.exe"
    if not program.is_file():
        raise RuntimeError("Установщик завершился, но CFORMA.exe отсутствует.")
    subprocess.Popen([str(program)], cwd=install_dir, close_fds=True)
    # Cleanup is best-effort after a successful installation and relaunch.
    try:
        setup.unlink()
        setup.parent.rmdir()
    except OSError:
        pass


def main() -> int:
    if len(sys.argv) == 1 and Path(sys.executable).name.casefold() == "insight downloader.exe":
        _start_legacy_migration(Path(sys.executable).resolve())
        return 0
    if sys.argv[1:2] == ["--migrate-legacy"]:
        migration = argparse.ArgumentParser()
        migration.add_argument("--migrate-legacy", type=Path, required=True)
        migration.add_argument("--pid", type=int, required=True)
        args = migration.parse_args()
        _install_legacy_update(args.migrate_legacy.resolve(), args.pid)
        return 0
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--archive", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--exe", required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()

    archive = Path(args.archive).resolve()
    target = Path(args.target).resolve()
    target.mkdir(parents=True, exist_ok=True)

    _wait_for_process(args.pid)
    time.sleep(0.4)

    staging = Path(tempfile.mkdtemp(prefix="CFORMAUpdate-"))
    try:
        _safe_extract(archive, staging)
        _copy_payload(staging, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        try:
            archive.unlink(missing_ok=True)
        except Exception:
            pass

    _update_uninstall_version(args.version)

    exe = target / args.exe
    if exe.is_file():
        subprocess.Popen([str(exe)], cwd=str(target), close_fds=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        message = f"Не удалось установить обновление: {exc}"
        _write_log(message)
        _show_error(message)
        raise SystemExit(1)
