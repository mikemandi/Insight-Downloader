[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^v\d+\.\d+\.\d+$')][string]$Tag,
    [Parameter(Mandatory)][ValidateSet('public', 'draft')][string]$Mode
)

$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'Run on a disposable GitHub-hosted Windows runner; this test installs both applications under HKCU.'
}
$qa = Join-Path $env:RUNNER_TEMP 'legacy-upgrade'
$installDir = Join-Path $qa 'Installed application'
$folder = Join-Path $qa 'Existing downloads'
$version = $Tag.Substring(1)
$oldName = 'Insight Downloader.exe'
$exePath = Join-Path $installDir 'CFORMA.exe'
$uninstall = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6D327C95-E67D-49D5-8EF9-20A7785D98B6}_is1'
$preferences = 'HKCU:\Software\Insight Development'
if ((Test-Path $uninstall) -or (Test-Path $preferences)) { throw 'Expected a clean runner user profile' }

function Wait-For($description, [scriptblock]$probe, [int]$seconds = 60) {
    $deadline = [DateTime]::UtcNow.AddSeconds($seconds)
    do {
        $result = & $probe
        if ($result) { return $result }
        Start-Sleep -Milliseconds 300
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "Timed out waiting for $description"
}

function Get-Button($appId, $name) {
    $ae = [System.Windows.Automation.AutomationElement]
    $pidFilter = [System.Windows.Automation.PropertyCondition]::new($ae::ProcessIdProperty, [int]$appId)
    $nameFilter = [System.Windows.Automation.PropertyCondition]::new($ae::NameProperty, $name)
    $scope = [System.Windows.Automation.TreeScope]
    foreach ($window in $ae::RootElement.FindAll($scope::Children, $pidFilter)) {
        try {
            $button = $window.FindFirst($scope::Descendants, $nameFilter)
            if ($button -and $button.Current.IsEnabled -and -not $button.Current.IsOffscreen) { return $button }
        } catch [System.Windows.Automation.ElementNotAvailableException] { continue }
    }
}

$env:QT_ACCESSIBILITY = '1'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$installer = Join-Path $qa 'InsightDownloaderSetup-v0.7.3.exe'
if ((Get-FileHash -LiteralPath $installer).Hash -ne '0D65BBA3484671DDFE2BD0EE82C05470A3E515F5B798317A865882A6B0AA3266') {
    throw 'Unexpected v0.7.3 installer digest'
}
$installed = Start-Process -FilePath $installer -ArgumentList @(
    '/VERYSILENT', '/CURRENTUSER', '/NORESTART', '/SUPPRESSMSGBOXES', '/TASKS=desktopicon', "/DIR=`"$installDir`""
) -Wait -PassThru -WindowStyle Hidden
if ($installed.ExitCode -ne 0) { throw "Legacy installer exited with $($installed.ExitCode)" }
if ((Get-ItemProperty $uninstall).DisplayVersion -ne '0.7.3') { throw 'Legacy installation is missing' }

New-Item -ItemType Directory -Path $folder | Out-Null
$sample = Join-Path $folder 'existing.mp4'
[IO.File]::WriteAllText($sample, 'preserve this download')
$sampleHash = (Get-FileHash $sample).Hash
$oldPrefs = New-Item -Path "$preferences\Insight Downloader" -Force
foreach ($entry in @{ theme='light'; mode='mp3'; output_dir=$folder; auto_updates='true' }.GetEnumerator()) {
    New-ItemProperty -LiteralPath $oldPrefs.PSPath -Name $entry.Key -Value $entry.Value -Force | Out-Null
}
$oldExe = Join-Path $installDir $oldName
$old = Start-Process -FilePath $oldExe -WorkingDirectory $installDir -PassThru -WindowStyle Hidden
[void](Wait-For 'the v0.7.3 window' {
    $old.Refresh()
    $old.MainWindowTitle -eq 'Insight Downloader'
})
if ($Mode -eq 'draft') {
    # The stock updater accepts this exact command from the running v0.7.3 GUI.
    # The draft is intentionally absent from the public /releases/latest API.
    $archive = Join-Path $qa 'InsightDownloader-update.zip'
    $helper = Join-Path $qa 'InsightUpdater.exe'
    Copy-Item -LiteralPath (Join-Path $installDir 'InsightUpdater.exe') -Destination $helper
    $updater = Start-Process -FilePath $helper -PassThru -WindowStyle Hidden -ArgumentList @(
        '--pid', $old.Id, '--archive', "`"$archive`"", '--target', "`"$installDir`"",
        '--exe', "`"$oldName`"", '--version', $version
    )
    if (-not $old.CloseMainWindow()) { throw 'Could not close v0.7.3' }
    if (-not $updater.WaitForExit(160000) -or $updater.ExitCode -ne 0) { throw 'Legacy updater failed' }
} else {
    $badge = Wait-For 'the automatic in-app update notification' { Get-Button $old.Id "Обновить · $version" }
    Write-Output "The stock v0.7.3 app offered version $version on startup"
    $badge.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    $confirm = Wait-For 'the download and update control' { Get-Button $old.Id 'Скачать и обновить' }
    $confirm.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}
$new = Wait-For 'CFORMA relaunch from the old installation directory' {
    Get-Process -Name CFORMA -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -eq $exePath -and $_.MainWindowTitle -eq 'CFORMA' } |
        Select-Object -First 1
} 200
[void](Wait-For 'the CFORMA download workspace' { Get-Button $new.Id 'Анализировать' })
if (-not $old.HasExited) { throw 'The old application is still running' }
$registration = Get-ItemProperty $uninstall
if ($registration.DisplayName -notlike 'CFORMA*' -or $registration.DisplayVersion -ne $version) {
    throw "Unexpected uninstall entry: $($registration.DisplayName) $($registration.DisplayVersion)"
}
if ((Get-Item -LiteralPath $exePath).VersionInfo.ProductVersion.Trim() -notmatch "^$([regex]::Escape($version))(\.0)?$") {
    throw 'The running executable version differs from the target release'
}
$newPrefs = Get-ItemProperty "$preferences\CFORMA"
if ($newPrefs.theme -ne 'light' -or $newPrefs.mode -ne 'mp3' -or $newPrefs.output_dir -ne $folder) {
    throw 'CFORMA did not import the existing theme, media mode and download directory'
}
if ((Get-FileHash $sample).Hash -ne $sampleHash) { throw 'An existing download changed' }
$shell = New-Object -ComObject WScript.Shell
foreach ($special in @('Programs', 'DesktopDirectory')) {
    $links = [Environment]::GetFolderPath($special)
    $newLink = Join-Path $links 'CFORMA.lnk'
    if (-not (Test-Path $newLink) -or $shell.CreateShortcut($newLink).TargetPath -ne $exePath) {
        throw "Missing CFORMA shortcut in $links"
    }
    if (Test-Path (Join-Path $links 'Insight Downloader.lnk')) { throw "Old shortcut remains in $links" }
}
Write-Output "v0.7.3 upgraded to $version; native relaunch, shortcuts, uninstall entry, preferences and file preservation passed."
[void]$new.CloseMainWindow()
