# Tests the Windows bundle and install.ps1 the way a stranger uses them (ci.yml, Windows PowerShell):
#   packaging\test_windows.ps1 DIST
# DIST is what packaging\build.py made. Needs Python on the PATH for the test server and smoke.py; the app itself runs with
# a PATH without any Python.
param([string]$Dist)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$python = (Get-Command python).Source
$work = Join-Path $env:TEMP 'chess review test'
if (Test-Path $work) { Remove-Item $work -Recurse -Force }
New-Item -ItemType Directory $work | Out-Null
$env:CHESS_REVIEW_HOME = "$work\home"
$env:CHESS_REVIEW_NO_BROWSER = '1'
$env:CHESS_REVIEW_CI = '1'
$port = 8765
$env:CHESS_REVIEW_DOWNLOADS = "http://127.0.0.1:$port"
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\WindowsPowerShell\v1.0"

function Assert($ok, $text) { if (-not $ok) { throw "FAILED: $text" } else { Write-Host "ok: $text" } }
function Smoke { & $python "$here\smoke.py" $env:CHESS_REVIEW_HOME @args; Assert ($LASTEXITCODE -eq 0) "smoke $args" }
function Running($folder) { @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith("$folder\", 'OrdinalIgnoreCase') }) }
function Wait-App {
    for ($i = 0; $i -lt 240; $i++) {
        $f = Get-ChildItem "$env:CHESS_REVIEW_HOME\running-*.json" -ErrorAction SilentlyContinue
        if ($f) { try { Invoke-WebRequest "http://127.0.0.1:$((Get-Content $f | ConvertFrom-Json).port)/api/app" -UseBasicParsing | Out-Null; return } catch { } }
        Start-Sleep -Milliseconds 500
    }
    Get-Content "$env:CHESS_REVIEW_HOME\app.log" -ErrorAction SilentlyContinue
    throw 'FAILED: the app did not start'
}

$copy = "$work\dist"
Copy-Item $Dist $copy -Recurse
$server = Start-Process $python -ArgumentList '-m', 'http.server', $port, '--bind', '127.0.0.1' -WorkingDirectory $copy -PassThru -WindowStyle Hidden
try {
    Assert (-not (Get-Command python -ErrorAction SilentlyContinue)) 'no Python on the PATH'

    Write-Host '--- the zip, unpacked by hand'
    $zip = "$work\by hand"
    Expand-Archive "$copy\ChessReview-windows.zip" $zip
    $bad = Get-ChildItem $zip -Recurse -Include *.exe, *.dll, *.pyd | Where-Object { (Get-AuthenticodeSignature $_.FullName).Status -ne 'Valid' }
    Write-Host 'Without a valid signature:' ($bad.Name -join ', ')
    Assert (-not ($bad | Where-Object Name -NotLike 'stockfish*')) 'everything but Stockfish has a valid signature'
    & "$zip\python.exe" "$zip\launch.py" --cli import-pgn "$here\..\tests\data\mini.pgn" --username alice
    Assert ($LASTEXITCODE -eq 0) 'import a game'
    Start-Process "$zip\Chess Review.exe"
    Wait-App
    Smoke --engine
    Assert ((Running $zip).Count -ge 2) 'runs from its own folder'
    Start-Process "$zip\Chess Review.exe" -ArgumentList 'launch.py', '--quit' -WorkingDirectory $zip -Wait
    Start-Sleep 2
    Assert ((Running $zip).Count -eq 0) 'stops completely'

    Write-Host '--- install.ps1'
    $app = "$env:LOCALAPPDATA\Programs\ChessReview"
    Invoke-RestMethod "$env:CHESS_REVIEW_DOWNLOADS/install.ps1" | Invoke-Expression
    Wait-App
    Smoke
    $desktop = "$([Environment]::GetFolderPath('Desktop'))\Chess Review.lnk"
    Assert (Test-Path $desktop) 'shortcut on the desktop'
    Assert (Test-Path "$([Environment]::GetFolderPath('Programs'))\Chess Review\Stop Chess Review.lnk") 'Start menu'
    Assert (-not (Get-Item "$app\Chess Review.exe" -Stream Zone.Identifier -ErrorAction SilentlyContinue)) 'no mark of the web'

    Write-Host '--- again, while it runs'
    Invoke-RestMethod "$env:CHESS_REVIEW_DOWNLOADS/install.ps1" | Invoke-Expression
    Wait-App
    Assert (-not (Test-Path "$app.old")) 'nothing left of the old one'

    Write-Host '--- an update from the page'
    & $python "$here\fake_update.py" $copy 99.0.0
    Smoke --update 99.0.0

    Write-Host '--- uninstall'
    $command = (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ChessReview').UninstallString
    cmd /c "$command -Quiet"
    Assert (-not (Test-Path $app)) 'the app is gone'
    Assert (-not (Test-Path $desktop)) 'the shortcut is gone'
    Assert (Test-Path "$env:CHESS_REVIEW_HOME\review.db") 'the games are still there'
    Write-Host 'ALL OK'
}
catch {
    Get-Content "$env:CHESS_REVIEW_HOME\app.log" -Tail 60 -ErrorAction SilentlyContinue
    throw
}
finally { Stop-Process $server.Id -Force }
