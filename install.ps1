# HomeFlix installer for Windows 10/11.
#
# One line, in PowerShell (not as administrator):
#     irm https://raw.githubusercontent.com/SentryLink-AI/HomeFLIX/main/install.ps1 | iex
#
# Or, from an extracted release zip: double-click install-windows.cmd.
#
# What it does:
#   1. downloads the latest HomeFlix release to %LOCALAPPDATA%\HomeFlix (when run with the one-liner)
#   2. installs Python 3.12 and ffmpeg with winget if they're missing
#   3. installs the server, asks for your media folder and (optionally) your TMDB token
#   4. adds a firewall rule for your home network only, and starts HomeFlix when you sign in
# Running it again updates HomeFlix and keeps your settings, library and watch progress.
# It never changes, moves or deletes anything in your media folder.
#
# Optional settings (set them in the same PowerShell window first):
#   $env:HOMEFLIX_MEDIA = 'D:\Movies'      media folder, so it isn't asked for
#   $env:HOMEFLIX_DIR   = 'C:\HomeFlix'    install folder (default %LOCALAPPDATA%\HomeFlix)
#   $env:HOMEFLIX_ZIP   = 'C:\Downloads\HomeFlix.zip'   install from a zip you already downloaded
#   $env:HOMEFLIX_NO_FIREWALL = 1  /  $env:HOMEFLIX_NO_AUTOSTART = 1  /  $env:HOMEFLIX_SKIP_TMDB = 1

& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with the progress bar on
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $repo = 'SentryLink-AI/HomeFLIX'

    function Say($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Yellow }
    function Ok($t)  { Write-Host "   [ok] $t" -ForegroundColor Green }
    function Fail($t) { Write-Host ""; Write-Host "HomeFlix was not installed: $t" -ForegroundColor Red }

    Write-Host ""
    Write-Host "HomeFlix installer" -ForegroundColor Cyan

    # Running from an extracted release (install-windows.cmd)? Then install right there.
    $here = if ($PSCommandPath) { Split-Path -Parent $PSCommandPath } else { $null }
    if ($here -and (Test-Path (Join-Path $here 'windows-server\install-server.ps1'))) {
        $dir = $here
        Ok "installing from $dir"
    } else {
        $dir = if ($env:HOMEFLIX_DIR) { $env:HOMEFLIX_DIR } else { Join-Path $env:LOCALAPPDATA 'HomeFlix' }
        Say "Downloading HomeFlix"
        $tmp = Join-Path ([IO.Path]::GetTempPath()) ("homeflix-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
        New-Item -ItemType Directory -Force $tmp | Out-Null
        try {
            $zip = Join-Path $tmp 'HomeFlix.zip'
            if ($env:HOMEFLIX_ZIP -and (Test-Path -LiteralPath $env:HOMEFLIX_ZIP)) {
                Copy-Item -LiteralPath $env:HOMEFLIX_ZIP $zip
                Ok "using $env:HOMEFLIX_ZIP"
            } else {
                $url = if ($env:HOMEFLIX_ZIP) { $env:HOMEFLIX_ZIP } else { "https://github.com/$repo/releases/latest/download/HomeFlix.zip" }
                try {
                    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
                    Ok "downloaded the latest release"
                } catch {
                    # No release published yet: fall back to the newest source on GitHub.
                    Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/$repo/archive/refs/heads/main.zip" -OutFile $zip
                    Ok "downloaded the latest source (no release found)"
                }
            }
            Expand-Archive -LiteralPath $zip -DestinationPath (Join-Path $tmp 'x') -Force
            $src = Get-ChildItem -Path (Join-Path $tmp 'x') -Recurse -Filter 'install-server.ps1' |
                Where-Object { $_.Directory.Name -eq 'windows-server' } | Select-Object -First 1
            if (-not $src) { Fail "the download doesn't look like a HomeFlix release."; return }
            $src = $src.Directory.Parent.FullName

            # Updating: stop the running server first. Your config, data and TMDB token are not in the
            # download, so copying over the old files keeps them.
            $stop = Join-Path $dir 'windows-server\stop-server.ps1'
            if (Test-Path $stop) { & powershell -NoProfile -ExecutionPolicy Bypass -File $stop | Out-Null }
            New-Item -ItemType Directory -Force $dir | Out-Null
            & robocopy $src $dir /E /NFL /NDL /NJH /NJS /NP /R:2 /W:1 | Out-Null
            if ($LASTEXITCODE -ge 8) { Fail "couldn't copy the files to $dir (robocopy error $LASTEXITCODE)."; return }
            $global:LASTEXITCODE = 0
            Ok "files are in $dir"
        } finally {
            Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
        }
    }

    # Media folder (only asked the first time).
    $installArgs = @('-Yes')
    if ($env:HOMEFLIX_NO_FIREWALL) { $installArgs += '-NoFirewall' }
    if ($env:HOMEFLIX_NO_AUTOSTART) { $installArgs += '-NoAutostart' }
    if ($env:HOMEFLIX_SKIP_TMDB) { $installArgs += '-SkipTmdb' }
    if (-not (Test-Path (Join-Path $dir 'server\config.yaml'))) {
        Say "Your media folder"
        $default = [Environment]::GetFolderPath('MyVideos')
        $media = $env:HOMEFLIX_MEDIA
        while (-not $media -or -not (Test-Path -LiteralPath $media -PathType Container)) {
            if ($media) { Write-Host "   Folder not found: $media" -ForegroundColor DarkYellow }
            Write-Host "   Where are your movies and series? Paste the folder path (for example D:\Movies)."
            $media = Read-Host "   Folder [$default]"
            if (-not $media) { $media = $default }
            $media = $media.Trim('"', ' ')
        }
        $installArgs += @('-MediaFolder', $media)
    }

    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $dir 'windows-server\install-server.ps1') @installArgs
    if ($LASTEXITCODE -ne 0) { Fail "see the messages above, fix the problem and run the installer again."; return }

    Write-Host ""
    Write-Host "All done. TV app: https://github.com/$repo/blob/main/docs/install-tv-app.md" -ForegroundColor Cyan
    Write-Host "   HomeFlix is installed in $dir. To update, run the same command again."
}
