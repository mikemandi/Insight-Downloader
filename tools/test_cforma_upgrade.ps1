[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^v\d+\.\d+\.\d+$')][string]$Tag,
    [Parameter(Mandatory)][ValidateSet('public', 'draft')][string]$Mode
)

$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'Run on a disposable GitHub-hosted Windows runner; this test installs CFORMA under HKCU.'
}
. (Join-Path $PSScriptRoot 'upgrade_test_windows.ps1')
$version = $Tag.Substring(1)
if ([version]$version -le [version]'0.8.3') { throw 'The target must be newer than the published baseline' }
$qa = Join-Path $env:RUNNER_TEMP 'cforma-upgrade'
$installDir = Join-Path $qa 'Installed application'
$program = Join-Path $installDir 'CFORMA.exe'
$config = Join-Path $installDir 'update_config.json'
$prefs = 'HKCU:\Software\Insight Development\CFORMA'
$uninstall = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6D327C95-E67D-49D5-8EF9-20A7785D98B6}_is1'
if ((Test-Path $uninstall) -or (Test-Path $prefs)) { throw 'Expected a clean runner profile' }

function Invoke-Control($handle, $caption) {
    $control = Wait-For $caption { Get-Button $handle $caption }
    $control.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}

function Assert-InstalledVersion($expected) {
    $resource = (Get-Item -LiteralPath $program).VersionInfo.ProductVersion.Trim()
    if ($resource -notmatch "^$([regex]::Escape($expected))(\.0)?$" -or
        (Get-ItemProperty -LiteralPath $uninstall).DisplayVersion -ne $expected) {
        throw "Installed file/registration version differs from $expected (file: $resource)"
    }
}

$setupPath = Join-Path $qa 'CFORMASetup-v0.8.3.exe'
if ((Get-FileHash -LiteralPath $setupPath).Hash -ne 'DBCFBBCB5DD1358FF7A40D6AB6623A7C1F1CFC21105526D9E42F0A1071FFDE5E') {
    throw 'Unexpected digest for the published v0.8.3 installer'
}
$setup = Start-Process -FilePath $setupPath -ArgumentList @(
    '/CURRENTUSER', '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/DIR=`"$installDir`""
) -PassThru -Wait -WindowStyle Hidden
if ($setup.ExitCode -ne 0) { throw "v0.8.3 installer exited with $($setup.ExitCode)" }
Assert-InstalledVersion '0.8.3'
if ((Get-Content -Raw -LiteralPath $config | ConvertFrom-Json).repository -cne 'mikemandi/Insight-Downloader') {
    throw 'Expected the original v0.8.3 repository configuration'
}

$folder = (New-Item -ItemType Directory -Path (Join-Path $qa 'Existing downloads')).FullName
$sample = Join-Path $folder 'existing.mp4'
[IO.File]::WriteAllText($sample, 'Existing download from before the in-app update.')
$sampleHash = (Get-FileHash -LiteralPath $sample).Hash
$choices = @{ theme='light'; mode='mp3'; output_dir=$folder; auto_updates='true' }
New-Item -Path $prefs -Force | Out-Null
foreach ($item in $choices.GetEnumerator()) {
    New-ItemProperty -LiteralPath $prefs -Name $item.Key -Value $item.Value -Force | Out-Null
}

Start-Process -FilePath $program -WorkingDirectory $installDir -WindowStyle Normal
$before = Wait-For 'the installed v0.8.3 app' { Find-AppWindow $program 'CFORMA' }
if ($Mode -eq 'public') {
    Invoke-Control $before.Handle "Обновить · $version"
    $offer = Wait-For 'the update offer' { Find-AppWindow $program "Обновление $version - CFORMA" }
    Invoke-Control $offer.Handle 'Скачать и обновить'
    Write-Output "Public startup notification and the v0.8.3 download/install button invoked for $Tag."
} else {
    # An unpublished draft is invisible to the stock client's /releases/latest.
    # Invoke the same updater with its real arguments and the verified draft bytes.
    $helper = Join-Path $qa 'CFORMAUpdater.exe'
    $archive = Join-Path $qa 'CFORMA-update.zip'
    Copy-Item -LiteralPath (Join-Path $installDir 'CFORMAUpdater.exe') -Destination $helper
    $updater = Start-Process -FilePath $helper -PassThru -WindowStyle Hidden -ArgumentList @(
        '--pid', $before.App.Id, '--archive', "`"$archive`"", '--target', "`"$installDir`"",
        '--exe', 'CFORMA.exe', '--version', $version
    )
    if (-not [UpgradeWindows]::PostMessage($before.Handle, 16, [IntPtr]::Zero, [IntPtr]::Zero)) {
        throw 'Could not close v0.8.3'
    }
    if (-not $updater.WaitForExit(180000) -or $updater.ExitCode -ne 0) { throw 'Draft updater failed' }
}

[void](Wait-For 'the old process to exit' { $before.App.HasExited } 180)
# Only the stock updater launches the second process.
$after = Wait-For 'automatic relaunch from the original installation' { Find-AppWindow $program 'CFORMA' } 150
if ($after.App.Id -eq $before.App.Id) { throw 'Expected a new app process' }
[void](Wait-For 'the new workspace' { Get-Button $after.Handle 'Анализировать' })
Assert-InstalledVersion $version
$channel = Get-Content -Raw -LiteralPath $config | ConvertFrom-Json
if ($channel.repository -cne 'mikemandi/CFORMA' -or $channel.channel -cne 'stable') {
    throw "Unexpected new update channel: $($channel.repository) $($channel.channel)"
}
if ((Get-FileHash -LiteralPath $sample).Hash -ne $sampleHash) { throw 'An existing download changed' }
$saved = Get-ItemProperty -LiteralPath $prefs
foreach ($item in $choices.GetEnumerator()) {
    if ($saved.($item.Key) -ne $item.Value) { throw "Changed preference: $($item.Key)" }
}
Invoke-Control $after.Handle 'Настройки'
$settingsWindow = Wait-For 'the relaunched app settings' { Find-AppWindow $program 'Настройки CFORMA' }
Invoke-Control $settingsWindow.Handle 'Проверить обновления'
[void](Wait-For 'successful canonical-channel update check' {
    Get-Button $settingsWindow.Handle 'Установлена последняя версия'
})
Write-Output "v0.8.3 upgraded to $version and relaunched; file, preferences and canonical stable update check passed."
