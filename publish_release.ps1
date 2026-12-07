$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Python = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { throw "Run setup_windows.cmd first." }
$Version = (& $Python -c "from app import __version__; print(__version__)").Trim()
$Tag = "v$Version"

$Repository = $env:CFORMA_GITHUB_REPOSITORY
if (-not $Repository) { $Repository = $env:INSIGHT_GITHUB_REPOSITORY }
if (-not $Repository -and (Test-Path "release_config.json")) {
    try {
        $ReleaseConfig = Get-Content "release_config.json" -Raw | ConvertFrom-Json
        if ($ReleaseConfig.repository) { $Repository = [string]$ReleaseConfig.repository }
    } catch {}
}
if (-not $Repository) {
    $Repository = (& $Python -c "from app.config import UPDATE_REPOSITORY; print(UPDATE_REPOSITORY)").Trim()
}
if (-not $Repository) { throw "GitHub repository is not configured." }
$Repository = $Repository.Trim().TrimEnd('/') -replace "^https?://github\.com/", "" -replace "\.git$", ""
$Repository = (& $Python -c "import sys; from app.config import canonical_repository; print(canonical_repository(sys.argv[1]))" $Repository).Trim()

if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
    throw "GitHub CLI (gh) not found. Install it and run 'gh auth login'."
}

$Assets = @(
    "release\CFORMASetup-v$Version.exe",
    "release\InsightDownloader-update.zip",
    "release\InsightDownloader-update.zip.sha256",
    "release\CFORMA-update.zip",
    "release\CFORMA-update.zip.sha256",
    "release\CFORMAMediaRuntime.7z",
    "release\CFORMAMediaRuntime.7z.sha256"
)

foreach ($Asset in $Assets) {
    if (-not (Test-Path $Asset)) { throw "Missing release asset: $Asset. Run build_release.cmd first." }
}

& $Python tools\verify_release.py release $Version $Repository
if ($LASTEXITCODE -ne 0) { throw "Release package verification failed." }

$InstallerUrl = "https://github.com/$Repository/releases/download/$Tag/CFORMASetup-v$Version.exe"
$ReleaseNotes = ""
if (Test-Path "CHANGELOG.md") {
    $History = Get-Content "CHANGELOG.md" -Raw -Encoding UTF8
    $Section = [regex]::Match($History, "(?ms)^# CFORMA $([regex]::Escape($Version))[ \t]*\r?\n(.*?)(?=^# |\z)")
    if ($Section.Success) { $ReleaseNotes = $Section.Value.Trim() }
}
# 0.7.3 renders these notes inside a modal that can prevent its updater from exiting.
if (-not $ReleaseNotes.Contains($InstallerUrl)) {
    $Guide = "[Скачать установщик CFORMA для Windows]($InstallerUrl)"
    $Guide += "`n`nВ Insight Downloader 0.7.3 откройте эту ссылку, нажмите «Позже», закройте приложение и запустите скачанный установщик."
    $ReleaseNotes = ($Guide + "`n`n" + $ReleaseNotes).Trim()
}
$NotesFile = [IO.Path]::GetTempFileName()
try {
    [IO.File]::WriteAllText($NotesFile, $ReleaseNotes, [Text.UTF8Encoding]::new($false))
    $Revision = (& git rev-parse --verify HEAD).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $Revision) { throw "Cannot identify the release revision." }
    & gh release create $Tag @Assets --repo $Repository --target $Revision --title "CFORMA $Tag" --notes-file $NotesFile --latest
    if ($LASTEXITCODE -ne 0) { throw "GitHub release publish failed." }
} finally {
    Remove-Item -LiteralPath $NotesFile -ErrorAction SilentlyContinue
}
Write-Host "Release $Tag published." -ForegroundColor Green
