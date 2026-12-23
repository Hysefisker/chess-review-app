# Removes Chess Review (started by Settings > Apps > Installed apps). Your games stay, unless you say otherwise.
param([switch]$Quiet, [switch]$DeleteGames)
$ErrorActionPreference = 'Stop'
$app = $PSScriptRoot
$data = if ($env:CHESS_REVIEW_HOME) { $env:CHESS_REVIEW_HOME } else { Join-Path $env:USERPROFILE '.chess-review' }

# Only ever remove a folder that really is an installed copy
if (-not (Test-Path "$app\installed.json") -or -not (Test-Path "$app\launch.py")) {
    Write-Host 'This is not an installed copy of Chess Review.'
    return
}
# The zip can be unpacked anywhere, also between other files (in Downloads): never delete that folder
if ($app -ne (Join-Path $env:LOCALAPPDATA 'Programs\ChessReview')) {
    Write-Host 'This copy came from the zip file. To remove it, close the app and delete its files yourself. Your games are kept.'
    if (-not $Quiet) { Read-Host 'Press Enter to close this window' | Out-Null }
    return
}
if (-not $Quiet) {
    $answer = Read-Host 'Remove Chess Review from this computer? [Y/n]'
    if ($answer -match '^\s*n') { return }
}

Set-Location $env:TEMP
try { Start-Process "$app\Chess Review.exe" -ArgumentList '"launch.py"', '--quit' -WorkingDirectory $app -Wait } catch { }
for ($i = 0; $i -lt 20; $i++) {
    $left = @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith("$app\", 'OrdinalIgnoreCase') })
    if (-not $left) { break }
    if ($i -ge 10) { $left | Stop-Process -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 500
}

# Shortcuts that point to this copy (the desktop one may belong to a copy that runs from its source)
$shell = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('Desktop') + '\Chess Review.lnk'      # not Join-Path: the folder can be missing
if ((Test-Path $desktop) -and $shell.CreateShortcut($desktop).TargetPath -eq "$app\Chess Review.exe") { Remove-Item $desktop }
$menu = [Environment]::GetFolderPath('Programs') + '\Chess Review'
if (Test-Path $menu) { Remove-Item $menu -Recurse -Force }
Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ChessReview' -Recurse -ErrorAction SilentlyContinue
Remove-Item $app -Recurse -Force
Write-Host 'Chess Review is removed.'

if (-not $Quiet -and -not $DeleteGames -and (Test-Path $data)) {
    $answer = Read-Host "Delete your games and progress too ($data)? This cannot be undone. [y/N]"
    $DeleteGames = $answer -match '^\s*y'
}
if ($DeleteGames) { if (Test-Path $data) { Remove-Item $data -Recurse -Force }; Write-Host 'Your games are deleted.' }
else { Write-Host "Your games are kept in $data." }
if (-not $Quiet) { Read-Host 'Press Enter to close this window' | Out-Null }
