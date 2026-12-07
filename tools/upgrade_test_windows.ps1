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
    [DllImport("user32.dll")] public static extern IntPtr GetDlgItem(IntPtr dialog, int controlId);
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
