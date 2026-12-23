# Installs Chess Review on Windows, or updates it. Nothing needs to be installed first, and it needs no administrator:
#
#   irm https://github.com/@REPO@/releases/latest/download/install.ps1 | iex
#
# The app goes to %LOCALAPPDATA%\Programs\ChessReview, with a shortcut on the desktop and in the Start menu. Your games
# are in the folder .chess-review in your user folder and stay when you update or remove the app.
# To remove it: Settings > Apps > Installed apps > Chess Review.

& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'    # Windows PowerShell downloads many times slower with its progress bar
    $repo = '@REPO@'
    $base = if ($env:CHESS_REVIEW_DOWNLOADS) { $env:CHESS_REVIEW_DOWNLOADS } else { "https://github.com/$repo/releases/latest/download" }
    $programs = Join-Path $env:LOCALAPPDATA 'Programs'
    $app = Join-Path $programs 'ChessReview'
    $new = "$app.new"
    $old = "$app.old"
    $zip = Join-Path $programs 'ChessReview-download.zip'

    # Closes only the app in this folder, and nothing else that happens to be Python or Stockfish
    function Stop-App {
        if (-not (Test-Path "$app\launch.py")) { return }
        try { Start-Process "$app\Chess Review.exe" -ArgumentList '"launch.py"', '--quit' -WorkingDirectory $app -Wait } catch { }
        for ($i = 0; $i -lt 20; $i++) {
            $left = @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith("$app\", 'OrdinalIgnoreCase') })
            if (-not $left) { return }
            if ($i -ge 10) { $left | Stop-Process -Force -ErrorAction SilentlyContinue }
            Start-Sleep -Milliseconds 500
        }
    }

    function New-Shortcut($path, $arguments, $description) {
        $s = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
        $s.TargetPath = "$app\Chess Review.exe"
        $s.Arguments = $arguments
        $s.WorkingDirectory = $app
        $s.IconLocation = "$app\icon.ico,0"
        $s.Description = $description
        $s.Save()
    }

    try {
        if (-not [Environment]::Is64BitOperatingSystem) { throw 'Chess Review needs a 64-bit Windows.' }
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072    # TLS 1.2
        New-Item -ItemType Directory -Force $programs | Out-Null

        Write-Host 'Downloading Chess Review (about 100 MB)...'
        $sums = "$zip.sums"
        Invoke-WebRequest "$base/SHA256SUMS" -OutFile $sums -UseBasicParsing
        $line = Get-Content $sums | Where-Object { $_ -match '^([0-9a-f]{64})  ChessReview-windows\.zip$' } | Select-Object -First 1
        Remove-Item $sums
        if (-not $line) { throw 'The download page is not complete. Please try again later.' }
        Invoke-WebRequest "$base/ChessReview-windows.zip" -OutFile $zip -UseBasicParsing
        if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $line.Substring(0, 64)) {
            throw 'The downloaded file is not the expected one, so it was thrown away. Please try again later.'
        }

        Write-Host 'Installing...'
        if (Test-Path $new) { Remove-Item $new -Recurse -Force }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $new)
        if (-not (Test-Path "$new\Chess Review.exe")) { throw 'The download does not contain what was expected.' }

        # Everything is here and checked: stop the old version and put the new one in its place
        if (Test-Path $app) {
            Stop-App
            if (Test-Path $old) { Remove-Item $old -Recurse -Force }
            try { [IO.Directory]::Move($app, $old) }
            catch { throw 'Chess Review is still in use. Restart the computer and run this again. The version you had still works.' }
        }
        try { [IO.Directory]::Move($new, $app) }
        catch { if (Test-Path $old) { [IO.Directory]::Move($old, $app) }; throw }
        if (Test-Path $old) { Remove-Item $old -Recurse -Force -ErrorAction SilentlyContinue }

        $version = (Get-Content "$app\current.txt" -Raw).Trim() -replace '^app-', ''
        # It is installed now. No shortcut (a desktop that is missing or protected) is no reason to say that it failed
        $where = 'There is a shortcut on your desktop.'
        try {
            $menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Chess Review'
            New-Item -ItemType Directory -Force $menu | Out-Null
            New-Shortcut (Join-Path $menu 'Chess Review.lnk') '' 'Open Chess Review in the browser'
            New-Shortcut (Join-Path $menu 'Stop Chess Review.lnk') '"launch.py" --quit' 'Stop Chess Review, which runs in the background'
        } catch { }
        try { New-Shortcut (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Chess Review.lnk') '' 'Open Chess Review in the browser' }
        catch { $where = "Windows did not allow a shortcut on the desktop. Open it from the Start menu, or here: $app\Chess Review.exe" }

        $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ChessReview'
        New-Item $key -Force | Out-Null
        $values = @{
            DisplayName = 'Chess Review'; DisplayVersion = $version; DisplayIcon = "$app\icon.ico"
            Publisher = 'Chess Review'; InstallLocation = $app; URLInfoAbout = "https://github.com/$repo"
            UninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$app\uninstall.ps1`""
        }
        foreach ($name in $values.Keys) { Set-ItemProperty $key $name $values[$name] }
        foreach ($name in 'NoModify', 'NoRepair') { Set-ItemProperty $key $name 1 -Type DWord }
        $size = (Get-ChildItem $app -Recurse -File | Measure-Object Length -Sum).Sum
        Set-ItemProperty $key EstimatedSize ([int]($size / 1KB)) -Type DWord

        Write-Host ''
        Write-Host "Chess Review $version is installed. $where" -ForegroundColor Green
        Write-Host 'It opens in your browser now. You can close this window.'
        if (-not $env:CHESS_REVIEW_NO_START) { Start-Process "$app\Chess Review.exe" -WorkingDirectory $app }
    }
    catch {
        # no 'exit': with irm | iex that would close the window before anyone can read this
        Write-Host ''
        Write-Host "Chess Review was not installed. $($_.Exception.Message)" -ForegroundColor Red
        Write-Host "To try again, run the same line again. Does it keep failing? Ask at https://github.com/$repo/issues"
        if ($env:CHESS_REVIEW_CI) { throw }
    }
    finally {
        foreach ($f in $zip, $new) { if (Test-Path $f) { Remove-Item $f -Recurse -Force -ErrorAction SilentlyContinue } }
    }
}
