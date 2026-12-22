<#
.SYNOPSIS
  Undo the optional onn cleanup from docs/onn-cleanup.md. Safe to re-run.

.DESCRIPTION
  1. Re-installs (for user 0) the 7 packages removed with `pm uninstall -k --user 0`.
  2. Re-enables com.google.android.videos (Live TV inputs / Google TV store).
  3. Removes the AdGuard Private DNS setting (baseline: unset).
  4. Turns off Projectivy's accessibility service (baseline: no services, accessibility_enabled=0),
     which hands the Home button back to the stock Google TV launcher.
  5. Resets the stock launcher's 'Display over other apps' app-op (set so the remote's
     app buttons work while Projectivy is in front).
  6. With -RemoveApps: also uninstalls Projectivy Launcher and TV Bro (both installed from the Play Store).

  Steps for things you didn't change just report that nothing was there to undo.

  A factory reset also restores everything.

.EXAMPLE
  .\docs\restore.ps1 -Device 192.168.1.40:5555 -DryRun      # print what would run, change nothing
  .\docs\restore.ps1 -Device 192.168.1.40:5555              # restore
  .\docs\restore.ps1 -Device 192.168.1.40:37123 -RemoveApps # Wireless debugging port; also uninstall Projectivy + TV Bro
#>
param(
    [Parameter(Mandatory = $true)][string]$Device,
    [switch]$DryRun,
    [switch]$RemoveApps
)

$ErrorActionPreference = 'Stop'
$adb = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'
if (-not (Test-Path $adb)) { $adb = 'adb' }

$removed = @(
    'com.google.android.youtube.tvmusic',
    'com.google.android.play.games',
    'com.google.android.marvin.talkback',
    'com.android.printspooler',
    'com.google.android.feedback',
    'com.android.tv.feedbackconsent',
    'com.google.android.syncadapters.calendar'
)
$disabled = @('com.google.android.videos')
$addedApps = @('com.spocky.projengmenu', 'com.phlox.tvwebbrowser')

function Invoke-Onn([string]$cmd) {
    if ($DryRun) { Write-Host "[dry-run] adb -s $Device shell $cmd"; return }
    $out = & $adb -s $Device shell $cmd 2>&1
    Write-Host ("{0,-75} -> {1}" -f $cmd, (($out | Out-String).Trim()))
}

if (-not $DryRun) {
    & $adb connect $Device | Out-Null
    $state = (& $adb -s $Device get-state 2>$null)
    if ($state -ne 'device') {
        Write-Error "onn not reachable at $Device. Enable Wireless debugging and pass -Device <ip:port>."
    }
}

Write-Host '== Re-install removed system packages for user 0'
foreach ($p in $removed) { Invoke-Onn "cmd package install-existing --user 0 $p" }
foreach ($p in $removed) { Invoke-Onn "pm enable --user 0 $p" }

Write-Host '== Re-enable disabled packages'
foreach ($p in $disabled) { Invoke-Onn "pm enable --user 0 $p" }

Write-Host '== Private DNS back to baseline (unset = automatic)'
Invoke-Onn 'settings delete global private_dns_mode'
Invoke-Onn 'settings delete global private_dns_specifier'

Write-Host '== Accessibility back to baseline (Projectivy stops overriding Home)'
Invoke-Onn 'settings delete secure enabled_accessibility_services'
Invoke-Onn 'settings put secure accessibility_enabled 0'

Write-Host '== Stock launcher overlay app-op back to default'
Invoke-Onn 'appops set com.google.android.apps.tv.launcherx SYSTEM_ALERT_WINDOW default'

if ($RemoveApps) {
    Write-Host '== Uninstall the apps added by the cleanup guide'
    foreach ($p in $addedApps) { Invoke-Onn "pm uninstall $p" }
}

if (-not $DryRun) {
    Write-Host '== Verify'
    Invoke-Onn 'pm list packages -d'
    Invoke-Onn 'settings get global private_dns_mode'
    Write-Host 'Done. Reboot the stick (adb reboot) to finish.'
}
