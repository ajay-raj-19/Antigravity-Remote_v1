param(
    [string]$ShortcutName = "Antigravity Remote IDE",
    [int]$Port = 8765,
    [int]$CdpPort = 9222,
    [switch]$SkipDesktop,
    [switch]$SkipStartMenu,
    [switch]$KeepAlive,
    [switch]$Remove
)

$ErrorActionPreference = "Stop"
$CompanionDir = Split-Path -Parent $PSScriptRoot
$RootDir = Split-Path -Parent $CompanionDir
$LauncherPath = Join-Path $PSScriptRoot "launch_remote_ide.ps1"

if (-not (Test-Path $LauncherPath)) {
    throw "Launcher script not found at $LauncherPath"
}

$Targets = @()
if (-not $SkipDesktop) {
    $DesktopDir = [Environment]::GetFolderPath("Desktop")
    if ($DesktopDir) { $Targets += (Join-Path $DesktopDir "$ShortcutName.lnk") }
}
if (-not $SkipStartMenu) {
    $ProgramsDir = [Environment]::GetFolderPath("Programs")
    if ($ProgramsDir) { $Targets += (Join-Path $ProgramsDir "$ShortcutName.lnk") }
}

if ($Remove) {
    foreach ($Path in $Targets) {
        if (Test-Path $Path) {
            Remove-Item $Path -Force
            Write-Host "Removed shortcut: $Path"
        }
    }
    exit 0
}

$IdeCandidates = @(
    "$env:LOCALAPPDATA\Programs\Antigravity IDE\Antigravity IDE.exe",
    "$env:LOCALAPPDATA\Programs\Antigravity\Antigravity.exe"
)
$IdeExe = $IdeCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
$VenvPython = Join-Path $CompanionDir ".venv\Scripts\python.exe"
$IconPath = if ($IdeExe) { "$IdeExe,0" } elseif (Test-Path $VenvPython) { "$VenvPython,0" } else { "powershell.exe,0" }

$ArgParts = @(
    "-NoProfile",
    "-WindowStyle", "Hidden",
    "-ExecutionPolicy", "Bypass",
    "-File", "`"$LauncherPath`"",
    "-Port", "$Port",
    "-CdpPort", "$CdpPort"
)
if ($KeepAlive) {
    $ArgParts += "-KeepAlive"
}
$Arguments = $ArgParts -join " "

$Shell = New-Object -ComObject WScript.Shell
foreach ($LnkPath in $Targets) {
    $Parent = Split-Path -Parent $LnkPath
    if (-not (Test-Path $Parent)) {
        New-Item -ItemType Directory -Path $Parent -Force | Out-Null
    }
    $Shortcut = $Shell.CreateShortcut($LnkPath)
    $Shortcut.TargetPath = "powershell.exe"
    $Shortcut.Arguments = $Arguments
    $Shortcut.WorkingDirectory = $RootDir
    # Minimized window style avoids console flash while PowerShell launches hidden
    $Shortcut.WindowStyle = 7
    $Shortcut.IconLocation = $IconPath
    $Shortcut.Description = "Launch Antigravity IDE with Remote companion auto-started"
    $Shortcut.Save()
    Write-Host "Created shortcut: $LnkPath" -ForegroundColor Green
}
