# Stops a HomeFlix server started by the "HomeFlix Server" scheduled task (or start-server.cmd).
#   powershell -ExecutionPolicy Bypass -File windows-server\stop-server.ps1
# Add -RemoveAutostart to also delete the scheduled task.
param([switch]$RemoveAutostart)
$server = Join-Path (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)) 'server'
Stop-ScheduledTask -TaskName 'HomeFlix Server' -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -like '*-m homeflix*' -and $_.ExecutablePath -like "$server*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force; "Stopped HomeFlix (PID $($_.ProcessId))" }
if ($RemoveAutostart) {
    Unregister-ScheduledTask -TaskName 'HomeFlix Server' -Confirm:$false -ErrorAction SilentlyContinue
    "Removed the 'HomeFlix Server' autostart task"
}
