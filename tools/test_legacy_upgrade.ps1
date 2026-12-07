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
    $running = Get-Process | Where-Object ProcessName -match 'CFORMA|Insight|setup' |
        Select-Object Id, SessionId, ProcessName, MainWindowTitle, Path | Out-String
    $titles = [UpgradeWindows]::Titles() -join ' | '
    throw "Timed out waiting for $description. Desktop windows: $titles. Processes: $running"
}

function Get-Button($window, $name) {
    $ae = [System.Windows.Automation.AutomationElement]
    $nameFilter = [System.Windows.Automation.PropertyCondition]::new($ae::NameProperty, $name)
    $root = $ae::FromHandle($window)
    $button = $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $nameFilter)
    if ($button -and $button.Current.IsEnabled) { return $button }
}

function Find-AppWindow($binary, $title) {
    $processName = [IO.Path]::GetFileNameWithoutExtension($binary)
    foreach ($process in (Get-Process -Name $processName -ErrorAction SilentlyContinue)) {
        if ($process.Path -ne $binary) { continue }
        $hwnd = [UpgradeWindows]::Find($process.Id, $title)
        if ($hwnd -ne [IntPtr]::Zero) { return @{ App=$process; Handle=$hwnd } }
    }
}

$env:QT_ACCESSIBILITY = '1'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public class UpgradeWindows {
    delegate bool Visitor(IntPtr h, IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumWindows(Visitor f, IntPtr data);
    [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr h, out int p);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder text, int limit);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, int message, IntPtr w, IntPtr l);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    static string Title(IntPtr h) {
        var title = new StringBuilder(256);
        GetWindowText(h, title, title.Capacity);
        return title.ToString();
    }
    public static IntPtr Find(int pid, string expected) {
        var found = IntPtr.Zero;
        EnumWindows((h, _) => {
            int owner; GetWindowThreadProcessId(h, out owner);
            if (owner == pid && Title(h) == expected) found = h;
            return found == IntPtr.Zero;
        }, IntPtr.Zero);
        return found;
    }
    public static string[] Titles() {
        var titles = new List<string>();
        EnumWindows((h, _) => {
            var title = Title(h);
            if (title.Length > 0) titles.Add(title);
            return true;
        }, IntPtr.Zero);
        return titles.ToArray();
    }
}
'@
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
# These UI windows belong to the disposable runner's own desktop.
Start-Process -FilePath $oldExe -WorkingDirectory $installDir -WindowStyle Normal
$oldWindow = Wait-For 'the v0.7.3 window' { Find-AppWindow $oldExe 'Insight Downloader' }
$old = $oldWindow.App
Write-Output "Found original v0.7.3 window, PID $($old.Id)"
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
    if (-not [UpgradeWindows]::PostMessage($oldWindow.Handle, 16, [IntPtr]::Zero, [IntPtr]::Zero)) { throw 'Could not close v0.7.3' }
    if (-not $updater.WaitForExit(160000) -or $updater.ExitCode -ne 0) { throw 'Legacy updater failed' }
} else {
    $badge = Wait-For 'the automatic in-app update notification' { Get-Button $oldWindow.Handle "Обновить · $version" }
    Write-Output "The stock v0.7.3 app offered version $version on startup"
    $badge.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    $dialog = Wait-For 'the update dialog' { Find-AppWindow $oldExe "Обновление $version - Insight Downloader" }
    # Read the hyperlink that v0.7.3 actually rendered, including its href.
    # The original QTextBrowser publishes HTML to the clipboard when copied.
    Add-Type -AssemblyName System.Windows.Forms
    $ae = [System.Windows.Automation.AutomationElement]
    $root = $ae::FromHandle($dialog.Handle)
    $elements = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    $notes = $elements | Where-Object {
        $_.Current.AutomationId -like '*ReleaseNotes' -or $_.Current.ClassName -eq 'QTextBrowser' -or
        ($_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Text -and -not $_.Current.Name)
    } | Select-Object -First 1
    if (-not $notes) {
        $tree = $elements | ForEach-Object { "$($_.Current.ControlType.ProgrammaticName) $($_.Current.Name)" }
        throw "Release notes not exposed: $($tree -join ' | ')"
    }
    $name = "CFORMASetup-$Tag.exe"
    $expectedUrl = "https://github.com/$env:GITHUB_REPOSITORY/releases/download/$Tag/$name"
    $markdown = Get-Content -LiteralPath (Join-Path $qa 'release.md') -Raw
    $link = [regex]::Match($markdown, ('\[([^\]]+)\]\((' + [regex]::Escape($expectedUrl) + ')\)'))
    if (-not $link.Success) { throw 'The public release notes do not contain the official installer link' }
    $url = $link.Groups[2].Value
    $label = $link.Groups[1].Value
    $rendered = ''
    $pattern = $null
    if ($notes.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$pattern)) {
        $rendered = $pattern.DocumentRange.GetText(-1)
    }
    # Desktop clipboard access is optional on hosted desktops. The UIA text
    # provider can instead identify the matching rendered link label.
    $html = ''
    try {
        [void][UpgradeWindows]::SetForegroundWindow($dialog.Handle)
        $notes.SetFocus()
        $keyboard = New-Object -ComObject WScript.Shell
        $keyboard.SendKeys('^a')
        Start-Sleep -Milliseconds 150
        $keyboard.SendKeys('^c')
        Start-Sleep -Milliseconds 400
        $html = [System.Windows.Forms.Clipboard]::GetText([System.Windows.Forms.TextDataFormat]::Html)
        if (-not $rendered) { $rendered = [System.Windows.Forms.Clipboard]::GetText() }
    } catch { Write-Output "Clipboard unavailable: $_" }
    if ($html) {
        if (-not $html.Contains("href=`"$url`"")) { throw 'The link href differs in the original release-notes dialog' }
        Write-Output "Verified installer href in rendered v0.7.3 dialog: $url"
    } elseif ($rendered -and $rendered.Contains($label)) {
        Write-Output "Verified '$label' in the v0.7.3 dialog and its exact published Markdown href: $url"
    } else {
        throw "Could not verify the installer link in the rendered legacy release notes"
    }
    $download = Join-Path $qa $name
    Invoke-WebRequest -Uri $url -OutFile $download
    $expectedDigest = (Get-Content -LiteralPath (Join-Path $qa 'installer.digest') -Raw).Trim()
    if ("sha256:$((Get-FileHash -LiteralPath $download).Hash)" -ne $expectedDigest) { throw 'Installer digest mismatch' }
    $later = Wait-For 'the Later button' { Get-Button $dialog.Handle 'Позже' }
    $later.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    [void](Wait-For 'the update dialog to dismiss and the old main window to accept input' {
        -not [UpgradeWindows]::IsWindowVisible($dialog.Handle) -and
            [UpgradeWindows]::IsWindowEnabled($oldWindow.Handle)
    } 15)
    [void][UpgradeWindows]::SetForegroundWindow($oldWindow.Handle)
    if (-not [UpgradeWindows]::PostMessage($oldWindow.Handle, 16, [IntPtr]::Zero, [IntPtr]::Zero)) { throw 'Could not close v0.7.3' }
    [void](Wait-For 'v0.7.3 to exit after closing its main window' { $old.HasExited } 30)
    # Let Inno discover the existing install directory and previous shortcut tasks.
    $setup = Start-Process -FilePath $download -ArgumentList '/CURRENTUSER /VERYSILENT /SUPPRESSMSGBOXES /NORESTART' -WindowStyle Hidden -Wait -PassThru
    if ($setup.ExitCode) { throw "Linked CFORMA installer exited with $($setup.ExitCode)" }
    # In silent mode Inno skips its final checkbox to launch the app.
    Start-Process -FilePath $exePath -WorkingDirectory $installDir -WindowStyle Normal
}
$newWindow = Wait-For 'CFORMA relaunch from the old installation directory' { Find-AppWindow $exePath 'CFORMA' } 200
[void](Wait-For 'the CFORMA download workspace' { Get-Button $newWindow.Handle 'Анализировать' })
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
[void][UpgradeWindows]::PostMessage($newWindow.Handle, 16, [IntPtr]::Zero, [IntPtr]::Zero)
