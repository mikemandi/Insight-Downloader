from __future__ import annotations

import os
from typing import Any

from PySide6.QtCore import QStandardPaths

from app.core.runtime import find_qjs, is_youtube_url


def common_options(url: str) -> dict[str, Any]:
    options: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }

    if is_youtube_url(url):
        options["extractor_args"] = {"youtube": {"fetch_pot": ["never"]}}

        # yt-dlp checks runtime compatibility and prefers installed Deno/Node
        # for faster player processing. QuickJS-NG ships with the desktop app.
        runtimes = {}
        search_dirs = [entry for entry in os.get_exec_path() if os.path.isabs(entry)]
        if search_dirs:
            for name in ("deno", "node"):
                executable = name + ".exe" if os.name == "nt" else name
                path = QStandardPaths.findExecutable(executable, search_dirs)
                if path:
                    runtimes[name] = {"path": path}
        qjs = find_qjs()
        if qjs:
            runtimes["quickjs"] = {"path": str(qjs)}
        options["js_runtimes"] = runtimes

    return options


def connection_interruption(message: str) -> str | None:
    low = message.lower()
    if any(detail in low for detail in (
        "timed out", "read timeout", "connect timeout", "connection timeout",
        "timeouterror", "readtimeout", "connecttimeout", "winerror 10060",
    )):
        return "Сервер долго не отвечал. Проверьте подключение и повторите попытку."

    if any(detail in low for detail in (
        "connection reset", "connection aborted", "remote end closed connection",
        "winerror 10054", "winerror 10053",
    )):
        return "Соединение с сервером прервалось. Повторите попытку."
    return None


def friendly_error(message: str) -> str:
    msg = message or "Неизвестная ошибка."
    low = msg.lower()

    if any(detail in low for detail in ("getaddrinfo failed", "failed to resolve", "name resolution")):
        return (
            "Не удалось определить IP-адрес сервера. Проверьте подключение и настройки DNS "
            "в Windows, затем повторите попытку. Если используете прокси, проверьте его адрес."
        )

    if interruption := connection_interruption(msg):
        return interruption

    if "sign in to confirm" in low and "not a bot" in low:
        return (
            "YouTube запросил подтверждение аккаунта для этой сети. "
            "Повторите попытку позже или попробуйте другое подключение."
        )

    if "po token" in low or "pot provider" in low:
        return (
            "YouTube требует дополнительное подтверждение для этого формата. "
            "Повторите анализ и выберите другое доступное качество."
        )

    if "javascript runtime" in low or "ejs" in low or "quickjs" in low or "qjs" in low:
        return (
            "Не найден JavaScript-движок QuickJS. В production-сборке он поставляется вместе с приложением. "
            "Если вы запускаете проект из исходников, выполните tools\\fetch_qjs.ps1.\n\n"
            f"Техническая ошибка:\n{msg}"
        )

    if "ffmpeg" in low or "ffprobe" in low:
        return (
            "Медиадвижок FFmpeg ещё не установлен. CFORMA устанавливает его автоматически при первом запуске "
            "и повторно использует в следующих версиях.\n\n"
            f"Техническая ошибка:\n{msg}"
        )

    return msg
