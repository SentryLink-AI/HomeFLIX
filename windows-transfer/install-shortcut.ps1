# Creates "HomeFlix Transfer" shortcuts on the Desktop and in the Start menu.
# Run once:  powershell -ExecutionPolicy Bypass -File windows-transfer\install-shortcut.ps1
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$script = Join-Path $here 'homeflix_transfer.py'

# Find Python 3.10+; pythonw runs the tool without a console window.
$py = $null
$cands = @()
foreach ($v in '3.13', '3.12', '3.11', '3.10') { if (Get-Command py -ErrorAction SilentlyContinue) { $cands += ,@('py', "-$v") } }
if (Get-Command python -ErrorAction SilentlyContinue) { $cands += ,@('python') }
foreach ($dir in @("$env:LOCALAPPDATA\Programs\Python", "$env:ProgramFiles")) {
  Get-ChildItem -Path $dir -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue | Sort-Object Name -Descending |
    ForEach-Object { $exe = Join-Path $_.FullName 'python.exe'; if (Test-Path $exe) { $cands += ,@($exe) } }
}
foreach ($c in $cands) {
  try {
    $out = & $c[0] @($c | Select-Object -Skip 1) -c "import sys; print(sys.executable if sys.version_info >= (3,10) else '')" 2>$null
    if ($LASTEXITCODE -eq 0 -and $out) { $py = $out.Trim(); break }
  } catch { }
}
if (-not $py) { throw "Python 3.10 or newer not found. Install it from https://www.python.org/downloads/windows/ and run this again." }
$pyw = Join-Path (Split-Path $py) 'pythonw.exe'
if (-not (Test-Path $pyw)) { throw "pythonw.exe not found next to $py" }

$shell = New-Object -ComObject WScript.Shell
$targets = @(
  [Environment]::GetFolderPath('Desktop'),
  (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs')
)
foreach ($dir in $targets) {
  $lnk = $shell.CreateShortcut((Join-Path $dir 'HomeFlix Transfer.lnk'))
  $lnk.TargetPath = $pyw
  $lnk.Arguments = '"' + $script + '"'
  $lnk.WorkingDirectory = $here
  $lnk.Description = 'Copy movies and series to your HomeFlix server'
  $lnk.IconLocation = "$env:SystemRoot\System32\imageres.dll,1023"
  $lnk.Save()
  Write-Output "Created $($lnk.FullName)"
}
