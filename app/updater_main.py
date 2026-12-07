from __future__ import annotations

import argparse
import ctypes
import json
import msvcrt
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
import zipfile
from contextlib import contextmanager, suppress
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


def _package_paths(payload: Path) -> list[Path]:
    required = ("CFORMA.exe", "CFORMAUpdater.exe", "update_config.json", "bin/qjs.exe")
    if not all((payload / name).is_file() for name in required) or not (payload / "_internal").is_dir():
        raise RuntimeError("Архив не содержит полной сборки CFORMA для Windows.")
    if (payload / ".cforma-update").exists():
        raise RuntimeError("Некорректное содержимое архива CFORMA.")

    # Switch the PyInstaller runtime as one unit to remove obsolete modules.
    # Merge other directories file by file to preserve local tools in bin/.
    paths = [Path("_internal")]
    for item in payload.iterdir():
        if item.name == "_internal":
            continue
        files = item.rglob("*") if item.is_dir() else (item,)
        paths.extend(file.relative_to(payload) for file in files if file.is_file())
    # Replace the launchable program last.
    return sorted(paths, key=lambda path: (path.name == "CFORMA.exe", str(path)))


def _rollback_install(target: Path, work: Path) -> None:
    journal = work / "pending.json"
    if not journal.is_file():
        return
    for relative, existed in reversed(json.loads(journal.read_text(encoding="utf-8"))):
        relative = Path(relative)
        if not relative.parts or relative.anchor or ".." in relative.parts or relative.parts[0].casefold() == work.name:
            raise RuntimeError("Недопустимый путь в журнале обновления.")
        destination = target / relative
        staged = work / "payload" / relative
        saved = work / "backup" / relative
        if destination.resolve() != destination or not destination.is_relative_to(target):
            raise RuntimeError("Недопустимый путь в журнале обновления.")
        if not saved.exists() and existed:
            continue
        if staged.exists() and destination.exists():
            # A file backup was created but replacement never took place.
            continue
        if destination.exists():
            destination.replace(staged)
        if saved.exists():
            saved.replace(destination)
    journal.unlink()


def _launch_app(target: Path, check_startup: bool = False) -> None:
    process = subprocess.Popen(
        [str(target / "CFORMA.exe")],
        cwd=target,
        env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        close_fds=True,
    )
    if check_startup:
        try:
            code = process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            return
        if code:
            raise RuntimeError(f"CFORMA завершилась при запуске с кодом {code}.")


@contextmanager
def _install_lock(work: Path):
    if work.resolve() != work:
        raise RuntimeError("Служебная папка обновлений перенаправлена.")
    work.mkdir(exist_ok=True)
    try:
        # O_TEMPORARY removes the lock file when the last handle closes,
        # including abnormal process termination.
        fd = os.open(work / "apply.lock", os.O_CREAT | os.O_RDWR | os.O_TEMPORARY)
        with os.fdopen(fd, "r+b") as stream:
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("Уже выполняется другое обновление CFORMA.") from exc
            yield
    finally:
        with suppress(OSError):
            work.rmdir()


def _swap_package_file(relative: Path, target: Path, payload: Path, backup: Path) -> None:
    destination = target / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        saved = backup / relative
        saved.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_dir():
            destination.replace(saved)
        else:
            # Keep the executable present until the atomic replace.
            try:
                os.link(destination, saved)
            except OSError:
                shutil.copy2(destination, saved)
    (payload / relative).replace(destination)


def _apply_package(target: Path, archive: Path) -> None:
    work = target / ".cforma-update"
    with _install_lock(work):
        # A helper interrupted between renames leaves its rollback plan intact.
        _rollback_install(target, work)
        payload = work / "payload"
        backup = work / "backup"
        journal = work / "pending.json"
        try:
            for directory in (payload, backup):
                if directory.exists():
                    shutil.rmtree(directory)
                directory.mkdir()
            _safe_extract(archive, payload)
            plan = []
            for relative in _package_paths(payload):
                destination = target / relative
                if destination.resolve() != destination:
                    raise RuntimeError(f"Путь установки перенаправлен: {destination}")
                if destination.exists() and destination.is_dir() != (payload / relative).is_dir():
                    raise RuntimeError(f"Конфликт файла и каталога в папке установки: {destination}")
                plan.append((str(relative), destination.exists()))
            pending = work / "pending.tmp"
            pending.write_text(json.dumps(plan), encoding="utf-8")
            pending.replace(journal)
            for relative, _ in plan:
                _swap_package_file(Path(relative), target, payload, backup)
            _launch_app(target, check_startup=True)
            journal.unlink()
        except Exception:
            _rollback_install(target, work)
            if (target / "CFORMA.exe").is_file():
                try:
                    _launch_app(target)
                except OSError as exc:
                    _write_log(f"Не удалось открыть предыдущую версию CFORMA: {exc}")
            raise
        finally:
            if not journal.exists():
                for directory in (payload, backup):
                    shutil.rmtree(directory, ignore_errors=True)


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


def _update_uninstall_version(version: str, target: Path) -> None:
    if os.name != "nt":
        return
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6D327C95-E67D-49D5-8EF9-20A7785D98B6}_is1"
    access = winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, key_path, 0, access) as key:
                location = winreg.QueryValueEx(key, "InstallLocation")[0]
                if Path(location).resolve() != target:
                    continue
                winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, version)
                parts = version.split(".")
                if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                    winreg.SetValueEx(key, "VersionMajor", 0, winreg.REG_DWORD, int(parts[0]))
                    winreg.SetValueEx(key, "VersionMinor", 0, winreg.REG_DWORD, int(parts[1]))
                return
        except OSError:
            continue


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
    if args.exe.casefold() != "cforma.exe" or not (target / "CFORMA.exe").is_file():
        raise RuntimeError("Установленная версия CFORMA не найдена.")
    _wait_for_process(args.pid)
    _apply_package(target, archive)
    _update_uninstall_version(args.version, target)
    try:
        archive.unlink(missing_ok=True)
    except OSError:
        pass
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
