<#
.SYNOPSIS
  Installs the HomeFlix server on Windows 10/11.

.DESCRIPTION
  Run from the extracted release folder:
      powershell -ExecutionPolicy Bypass -File windows-server\install-server.ps1

  It:
    1. checks for Python 3.10+ and ffmpeg/ffprobe (and tells you how to install them)
    2. creates server\.venv and installs the server into it
    3. writes server\config.yaml for your media folder
    4. optionally saves your TMDB token (input hidden) to server\tmdb-credentials.txt
    5. optionally adds a Windows Firewall rule for your home network only (needs admin; asks UAC)
    6. optionally starts HomeFlix automatically when you sign in

  It never changes, moves or deletes anything in your media folder.

.PARAMETER MediaFolder
  The folder with your movies and series (e.g. D:\Movies). Asked for if omitted.
#>
param(
    [string]$MediaFolder,
    [switch]$NoFirewall,
    [switch]$NoAutostart,
    [switch]$SkipTmdb
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$server = Join-Path $root 'server'
if (-not (Test-Path (Join-Path $server 'pyproject.toml'))) { throw "Can't find the server folder at $server. Run this from the extracted release." }

function Say($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Yellow }
function Ok($t)  { Write-Host "   [ok] $t" -ForegroundColor Green }
function Warn($t){ Write-Host "   [!]  $t" -ForegroundColor DarkYellow }

# ---------------------------------------------------------------- Python
Say "Python"
$py = $null
$cands = @(@('py', '-3.13'), @('py', '-3.12'), @('py', '-3.11'), @('py', '-3.10'), @('python'))
# Also look where the python.org installer puts it when "Add to PATH" wasn't ticked.
foreach ($dir in @("$env:LOCALAPPDATA\Programs\Python", "$env:ProgramFiles", "${env:ProgramFiles(x86)}")) {
    Get-ChildItem -Path $dir -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending | ForEach-Object {
            $exe = Join-Path $_.FullName 'python.exe'
            if (Test-Path $exe) { $cands += ,@($exe) }
        }
}
foreach ($cand in $cands) {
    $exe = $cand[0]; $args0 = @($cand | Select-Object -Skip 1)
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    try {
        $out = & $exe @args0 -c "import sys; print(sys.executable if sys.version_info >= (3,10) else '')" 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { $py = $out.Trim(); break }
    } catch { }
}
if (-not $py) {
    Warn "Python 3.10 or newer was not found."
    Write-Host "   Install it from https://www.python.org/downloads/windows/ (tick 'Add python.exe to PATH'),"
    Write-Host "   or run:  winget install Python.Python.3.12"
    Write-Host "   then run this script again."
    exit 1
}
Ok "Python: $py"

# ---------------------------------------------------------------- ffmpeg
Say "ffmpeg"
$ffprobe = Get-Command ffprobe -ErrorAction SilentlyContinue
if (-not $ffprobe) {
    Warn "ffprobe (part of ffmpeg) was not found on PATH."
    Write-Host "   Install it with:  winget install Gyan.FFmpeg"
    Write-Host "   (or download from https://www.gyan.dev/ffmpeg/builds/ and add its bin folder to PATH),"
    Write-Host "   then open a NEW PowerShell window and run this script again."
    exit 1
}
Ok "ffprobe: $($ffprobe.Source)"

# ---------------------------------------------------------------- install
Say "Installing the server"
Push-Location $server
try {
    if (-not (Test-Path '.venv\Scripts\python.exe')) { & $py -m venv .venv; if ($LASTEXITCODE) { throw "venv failed" } }
    & .\.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
    & .\.venv\Scripts\python.exe -m pip install --quiet .
    if ($LASTEXITCODE) { throw "pip install failed" }
    $ver = & .\.venv\Scripts\python.exe -c "import homeflix; print(homeflix.__version__)"
    Ok "HomeFlix $ver installed in server\.venv"
} finally { Pop-Location }

# ---------------------------------------------------------------- config
Say "Media folder"
$cfg = Join-Path $server 'config.yaml'
if (Test-Path $cfg) {
    Ok "kept your existing server\config.yaml"
} else {
    while (-not $MediaFolder -or -not (Test-Path -LiteralPath $MediaFolder -PathType Container)) {
        if ($MediaFolder) { Warn "Folder not found: $MediaFolder" }
        $MediaFolder = Read-Host "   Folder with your movies and series (e.g. D:\Movies)"
    }
    $mf = (Resolve-Path -LiteralPath $MediaFolder).Path -replace '\\', '/'
    $name = "HomeFlix ($env:COMPUTERNAME)"
    $yaml = @"
# HomeFlix server configuration (written by windows-server\install-server.ps1).
# Edit, then restart the server.
host: 0.0.0.0
port: 8765
server_name: "$name"
mdns: true

# Folders HomeFlix reads. It never changes, moves or deletes anything in them.
# type: auto decides per file (S01E02 in the name = episode, otherwise movie).
media_roots:
  - path: "$mf"
    type: auto

data_dir: data
temp_dir: null
max_transcodes: 1
ffmpeg: ffmpeg
ffprobe: ffprobe

tmdb:
  enabled: true
  language: en-US
  credentials_file: tmdb-credentials.txt

scan:
  on_startup: true
  interval_minutes: 360
  probe_workers: 2
"@
    [IO.File]::WriteAllText($cfg, $yaml, (New-Object Text.UTF8Encoding $false))
    Ok "wrote server\config.yaml (media: $mf)"
}

# ---------------------------------------------------------------- TMDB
Say "TMDB (posters and descriptions)"
$creds = Join-Path $server 'tmdb-credentials.txt'
if ((Test-Path $creds) -and ((Get-Item $creds).Length -gt 0)) {
    Ok "TMDB credentials already saved"
} elseif ($SkipTmdb) {
    Warn "skipped (-SkipTmdb); set it later in the TV app (Settings > TMDB credentials)"
} else {
    Write-Host "   Free account and token: https://www.themoviedb.org/settings/api"
    Write-Host "   Paste your 'API Read Access Token' (input hidden), or press Enter to skip"
    Write-Host "   and set it later in the TV app (Settings > TMDB credentials)."
    $sec = Read-Host "   Token" -AsSecureString
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
    if ($plain) {
        [IO.File]::WriteAllText($creds, "api access token: $plain`n", (New-Object Text.UTF8Encoding $false))
        $plain = $null
        # Only you (and SYSTEM/Administrators) can read it.
        icacls $creds /inheritance:r /grant:r "${env:USERNAME}:(R,W)" "SYSTEM:(F)" "Administrators:(F)" | Out-Null
        Ok "saved to server\tmdb-credentials.txt"
    } else { Warn "skipped" }
}

# ---------------------------------------------------------------- firewall
if (-not $NoFirewall) {
    Say "Windows Firewall"
    Write-Host "   The TV needs to reach this PC on TCP 8765 (and UDP 5353 to find it automatically)."
    Write-Host "   This adds rules that allow only devices on your local network ('LocalSubnet')."
    $a = Read-Host "   Add the firewall rules now? Windows will ask for admin permission. [Y/n]"
    if ($a -notmatch '^[Nn]') {
        $cmd = @'
Remove-NetFirewallRule -DisplayName 'HomeFlix server (LAN)' -ErrorAction SilentlyContinue
Remove-NetFirewallRule -DisplayName 'HomeFlix discovery (LAN)' -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName 'HomeFlix server (LAN)' -Direction Inbound -Protocol TCP -LocalPort 8765 -RemoteAddress LocalSubnet -Profile Private,Domain -Action Allow | Out-Null
New-NetFirewallRule -DisplayName 'HomeFlix discovery (LAN)' -Direction Inbound -Protocol UDP -LocalPort 5353 -RemoteAddress LocalSubnet -Profile Private,Domain -Action Allow | Out-Null
'@
        $p = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList '-NoProfile', '-Command', $cmd
        if ($p.ExitCode -eq 0) { Ok "firewall rules added (Private networks only)" } else { Warn "firewall rules were not added" }
        $prof = Get-NetConnectionProfile -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($prof -and $prof.NetworkCategory -eq 'Public') {
            Warn "Your network '$($prof.Name)' is set to Public. The rules only apply to Private networks."
            Write-Host "   Change it in Settings > Network & Internet > (your connection) > Network profile: Private."
        }
    }
}

# ---------------------------------------------------------------- autostart
if (-not $NoAutostart) {
    Say "Start automatically"
    $a = Read-Host "   Start HomeFlix automatically when you sign in to Windows? [Y/n]"
    if ($a -notmatch '^[Nn]') {
        $ps = "Set-Location -LiteralPath '$server'; & '.\.venv\Scripts\python.exe' -m homeflix --config config.yaml *> 'data\server.log'"
        New-Item -ItemType Directory -Force (Join-Path $server 'data') | Out-Null
        $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -Command `"$ps`""
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
        Register-ScheduledTask -TaskName 'HomeFlix Server' -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
        Start-ScheduledTask -TaskName 'HomeFlix Server'
        Ok "registered the 'HomeFlix Server' task and started it"
    } else {
        Write-Host "   Start it by hand with windows-server\start-server.cmd"
    }
}

# ---------------------------------------------------------------- check
Say "Check"
$okRun = $false
for ($i = 0; $i -lt 20; $i++) {
    try { Invoke-RestMethod -TimeoutSec 2 http://127.0.0.1:8765/api/health | Out-Null; $okRun = $true; break } catch { Start-Sleep 1 }
}
$route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | Sort-Object RouteMetric | Select-Object -First 1
$ip = if ($route) { (Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $route.ifIndex -ErrorAction SilentlyContinue | Select-Object -First 1).IPAddress } else { 'this-pc' }
if ($okRun) { Ok "HomeFlix is running: http://${ip}:8765" } else { Warn "Not running yet. Start it with windows-server\start-server.cmd" }
Write-Host ""
Write-Host "Next: install the TV app (docs\install-tv-app.md). It finds this server by itself."
