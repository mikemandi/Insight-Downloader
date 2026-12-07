from __future__ import annotations

APP_NAME = "CFORMA"
APP_ID = "InsightDevelopment.CFORMA.Desktop"
PUBLISHER = "Insight Development"

# Public production repository used by update checks and runtime bootstrap.
# A generated update_config.json may still override this value in packaged builds.
UPDATE_REPOSITORY = "mikemandi/CFORMA"
UPDATE_REPOSITORY_ID = 1395037626
UPDATE_ASSET_NAME = "CFORMA-update.zip"
GITHUB_API_VERSION = "2026-03-10"
UPDATE_CHECK_DELAY_MS = 1800

RUNTIME_ASSET_NAME = "CFORMAMediaRuntime.7z"
LEGACY_RUNTIME_ASSET_NAME = "InsightMediaRuntime.7z"


def canonical_repository(repository: str) -> str:
    if repository.casefold() in {"mikemandi/insight-downloader", UPDATE_REPOSITORY.casefold()}:
        return UPDATE_REPOSITORY
    return repository


def media_runtime_asset(assets: list[dict]) -> dict | None:
    """The pre-rebrand archive also contains only FFmpeg and ffprobe."""
    for name in (RUNTIME_ASSET_NAME, LEGACY_RUNTIME_ASSET_NAME):
        for asset in assets:
            if asset.get("name") == name:
                return asset
    return None
