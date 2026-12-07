"""Build the notes displayed by GitHub and both generations of the Windows app."""

import re
import sys
from pathlib import Path


def release_notes(version: str, repository: str, history: str) -> str:
    # 0.7.3 renders this shared Markdown in a small scrollable dialog and its
    # built-in install button may try to overwrite the still-running program.
    installer = f"https://github.com/{repository}/releases/download/v{version}/CFORMASetup-v{version}.exe"
    guide = (
        f"**Insight Downloader 0.7.3** · [Скачать установщик CFORMA]({installer})\n\n"
        "Нажмите ссылку выше, выберите **Позже**, закройте Insight Downloader и запустите скачанный установщик. "
        "Кнопка **Скачать и обновить** в версии 0.7.3 может вызвать ошибку **[Errno 13] Permission denied**.\n\n"
        "Если ошибка уже появилась, нажмите **ОК** и закройте все окна Insight Downloader. "
        "Если окно зависло, перезагрузите Windows и сразу запустите установщик. "
        "Он сохранит вашу тему, папку загрузок и скачанные файлы. "
        "Для версий 0.5.0 и 0.7.2 используйте тот же установщик."
    )
    section = re.search(rf"^# CFORMA {re.escape(version)}[ \t]*\r?$.*?(?=^# |\Z)", history, re.M | re.S)
    details = section.group().strip() if section else f"# CFORMA {version}"
    return f"{guide}\n\n{details}\n"


if __name__ == "__main__":
    version, repo, output = sys.argv[1:]
    changelog = Path(__file__).resolve().parents[1] / "CHANGELOG.md"
    history = changelog.read_text(encoding="utf-8") if changelog.is_file() else ""
    Path(output).write_text(release_notes(version, repo, history), encoding="utf-8")
