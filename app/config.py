from __future__ import annotations

APP_NAME = "CFORMA"
APP_ID = "InsightDevelopment.CFORMA.Desktop"
PUBLISHER = "Insight Development"

# Public production repository used by update checks and runtime bootstrap.
# A generated update_config.json may still override this value in packaged builds.
UPDATE_REPOSITORY = "mikemandi/Insight-Downloader"
UPDATE_ASSET_NAME = "CFORMA-update.zip"
GITHUB_API_VERSION = "2026-03-10"
UPDATE_CHECK_DELAY_MS = 1800

RUNTIME_ASSET_NAME = "CFORMAMediaRuntime.7z"
LEGACY_RUNTIME_ASSET_NAME = "InsightMediaRuntime.7z"


def media_runtime_asset(assets: list[dict]) -> dict | None:
    """The pre-rebrand archive also contains only FFmpeg and ffprobe."""
    for name in (RUNTIME_ASSET_NAME, LEGACY_RUNTIME_ASSET_NAME):
        for asset in assets:
            if asset.get("name") == name:
                return asset
    return None
