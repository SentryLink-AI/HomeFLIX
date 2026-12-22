<#
.SYNOPSIS
  Installs the HomeFlix server on Windows 10/11.

.DESCRIPTION
  Run from the extracted release folder:
      powershell -ExecutionPolicy Bypass -File windows-server\install-server.ps1

  It:
    1. checks for Python 3.10+ and ffmpeg/ffprobe, and installs them with winget if they're missing
    2. creates server\.venv and installs the server into it
    3. writes server\config.yaml for your media folder
    4. optionally saves your TMDB token (input hidden) to server\tmdb-credentials.txt
    5. optionally adds a Windows Firewall rule for your home network only (needs admin; asks UAC)
    6. optionally starts HomeFlix automatically when you sign in

  It never changes, moves or deletes anything in your media folder.

.PARAMETER MediaFolder
  The folder with your movies and series (e.g. D:\Movies). Asked for if omitted.

.PARAMETER Yes
  Don't ask yes/no questions: install Python and ffmpeg with winget if they're missing, add the LAN-only
  firewall rules and start HomeFlix when you sign in. (The TMDB token is still asked for; Enter skips it.)
#>
param(
    [string]$MediaFolder,
    [switch]$NoFirewall,
    [switch]$NoAutostart,
    [switch]$SkipTmdb,
    [switch]$Yes
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$server = Join-Path $root 'server'
if (-not (Test-Path (Join-Path $server 'pyproject.toml'))) { throw "Can't find the server folder at $server. Run this from the extracted release." }

function Say($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Yellow }
function Ok($t)  { Write-Host "   [ok] $t" -ForegroundColor Green }
function Warn($t){ Write-Host "   [!]  $t" -ForegroundColor DarkYellow }
function Confirm-Step($q) { if ($Yes) { return $true }; return ((Read-Host "   $q [Y/n]") -notmatch '^[Nn]') }
function Update-SessionPath {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}
function Get-File($url, $out) {
    $ProgressPreference = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $out
}
# Installs a missing program: with winget when the PC has it, otherwise from the official download.
function Install-Prerequisite($wingetId, $what, [scriptblock]$direct) {
    if (-not (Confirm-Step "Install $what now?")) { return }
    Write-Host "   Installing $what (this can take a few minutes)..."
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        & winget install -e --id $wingetId --silent --accept-source-agreements --accept-package-agreements | Out-Host
    } else {
        try { & $direct } catch { Warn "download failed: $($_.Exception.Message)" }
    }
    Update-SessionPath
}

# ---------------------------------------------------------------- Python
Say "Python"
function Find-Python {
    $cands = @(@('py', '-3.13'), @('py', '-3.12'), @('py', '-3.11'), @('py', '-3.10'), @('python'))
    # Also look where the python.org installer (and winget) puts it when "Add to PATH" wasn't ticked.
    foreach ($dir in @("$env:LOCALAPPDATA\Programs\Python", "$env:ProgramFiles", "${env:ProgramFiles(x86)}")) {
        Get-ChildItem -Path $dir -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending | ForEach-Object {
                $exe = Join-Path $_.FullName 'python.exe'
                if (Test-Path $exe) { $cands += ,@($exe) }
            }
    }
    # Prints the base interpreter even when a virtual environment's python is first on PATH.
    $probe = "import sys, os; b = os.path.join(sys.base_prefix, 'python.exe'); " +
             "print((b if os.path.exists(b) else sys.executable) if sys.version_info >= (3, 10) else '')"
    foreach ($cand in $cands) {
        $exe = $cand[0]; $args0 = @($cand | Select-Object -Skip 1)
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        try {
            $out = & $exe @args0 -c $probe 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) { return $out.Trim() }
        } catch { }
    }
    return $null
}
$py = Find-Python
if (-not $py) {
    Warn "Python 3.10 or newer was not found."
    Install-Prerequisite 'Python.Python.3.12' 'Python 3.12' {
        $exe = Join-Path $env:TEMP 'python-3.12-installer.exe'
        Get-File 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' $exe
        # Just for this user: no admin needed.
        $p = Start-Process $exe -Wait -PassThru -ArgumentList '/quiet', 'InstallAllUsers=0', 'PrependPath=1',
            'Include_test=0', 'InstallLauncherAllUsers=0'
        Remove-Item $exe -ErrorAction SilentlyContinue
        if ($p.ExitCode -ne 0) { Warn "the Python installer ended with code $($p.ExitCode)" }
    }
    $py = Find-Python
}
if (-not $py) {
    Warn "Python 3.10 or newer is still missing."
    Write-Host "   Install it from https://www.python.org/downloads/windows/ (tick 'Add python.exe to PATH'),"
    Write-Host "   or run:  winget install Python.Python.3.12"
    Write-Host "   then run this script again."
    exit 1
}
Ok "Python: $py"

# ---------------------------------------------------------------- ffmpeg
Say "ffmpeg"
$ffDir = Join-Path $env:LOCALAPPDATA 'Programs\ffmpeg\bin'
function Find-Ffprobe {
    $c = Get-Command ffprobe -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    $places = @($ffDir, 'C:\ffmpeg\bin', "$env:ProgramFiles\ffmpeg\bin", "$env:LOCALAPPDATA\Microsoft\WinGet\Links")
    $places += @(Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin" -Directory -ErrorAction SilentlyContinue |
        ForEach-Object { $_.FullName })
    foreach ($d in $places) { $f = Join-Path $d 'ffprobe.exe'; if (Test-Path $f) { return $f } }
    return $null
}
$ffprobePath = Find-Ffprobe
if (-not $ffprobePath) {
    Warn "ffprobe (part of ffmpeg) was not found."
    Install-Prerequisite 'Gyan.FFmpeg' 'ffmpeg' {
        $zip = Join-Path $env:TEMP 'ffmpeg-release-essentials.zip'
        $x = Join-Path $env:TEMP 'homeflix-ffmpeg'
        Get-File 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' $zip
        Remove-Item -Recurse -Force $x -ErrorAction SilentlyContinue
        Expand-Archive -LiteralPath $zip -DestinationPath $x -Force
        $bin = Get-ChildItem $x -Recurse -Filter ffprobe.exe | Select-Object -First 1
        New-Item -ItemType Directory -Force $ffDir | Out-Null
        Copy-Item (Join-Path $bin.DirectoryName '*.exe') $ffDir -Force
        Remove-Item -Recurse -Force $x, $zip -ErrorAction SilentlyContinue
    }
    $ffprobePath = Find-Ffprobe
}
if (-not $ffprobePath) {
    Warn "ffprobe (part of ffmpeg) is still missing."
    Write-Host "   Install it with:  winget install Gyan.FFmpeg"
    Write-Host "   (or download from https://www.gyan.dev/ffmpeg/builds/ and add its bin folder to PATH),"
    Write-Host "   then open a NEW PowerShell window and run this script again."
    exit 1
}
Ok "ffprobe: $ffprobePath"
# Full paths in config.yaml, so the server finds them without relying on PATH.
$ffmpegFull = Join-Path (Split-Path -Parent $ffprobePath) 'ffmpeg.exe'
$ffmpegPath = if (Test-Path $ffmpegFull) { $ffmpegFull -replace '\\', '/' } else { 'ffmpeg' }
$ffprobePath = $ffprobePath -replace '\\', '/'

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
ffmpeg: "$ffmpegPath"
ffprobe: "$ffprobePath"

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
    if (Confirm-Step "Add the firewall rules now? Windows will ask for admin permission.") {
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
    if (Confirm-Step "Start HomeFlix automatically when you sign in to Windows?") {
        $ps = "Set-Location -LiteralPath '$server'; & '.\.venv\Scripts\python.exe' -m homeflix --config config.yaml *> 'data\server.log'"
        New-Item -ItemType Directory -Force (Join-Path $server 'data') | Out-Null
        $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -Command `"$ps`""
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
        Stop-ScheduledTask -TaskName 'HomeFlix Server' -ErrorAction SilentlyContinue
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
