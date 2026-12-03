from __future__ import annotations

from typing import Any

from app.core.runtime import find_qjs, is_youtube_url


def common_options(url: str) -> dict[str, Any]:
    options: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }

    if is_youtube_url(url):
        # yt-dlp selects its supported clients. QuickJS solves player
        # challenges locally, without an external PO-token provider.
        options["extractor_args"] = {"youtube": {"fetch_pot": ["never"]}}

        # yt-dlp-ejs needs an external JS runtime for current YouTube player
        # challenges. QuickJS-NG is bundled with the desktop build.
        qjs = find_qjs()
        if qjs:
            options["js_runtimes"] = {"quickjs": {"path": str(qjs)}}

    return options


def friendly_error(message: str) -> str:
    msg = message or "Неизвестная ошибка."
    low = msg.lower()

    if any(detail in low for detail in ("getaddrinfo failed", "failed to resolve", "name resolution")):
        return (
            "Не удалось определить IP-адрес сервера. Проверьте подключение и настройки DNS "
            "в Windows, затем повторите попытку. Если используете прокси, проверьте его адрес."
        )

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
