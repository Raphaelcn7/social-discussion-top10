# Run locally from a reviewed copy. No execution-policy or permanent PATH changes.
$ErrorActionPreference = "Stop"
$launcherArgs = $args
$baseDir = Join-Path $env:LOCALAPPDATA "social-discussion-top10"
$pythonDir = Join-Path $baseDir "python"
$pythonExe = $null
$candidates = @()
foreach ($dir in @($pythonDir, (Join-Path $env:LOCALAPPDATA "Python"), (Join-Path $env:LOCALAPPDATA "Programs\Python"))) {
    if (Test-Path -LiteralPath $dir -PathType Container) {
        $candidates += @(Get-ChildItem -Path (Join-Path $dir "*\python.exe") -File -ErrorAction SilentlyContinue | Select-Object -ExpandProperty FullName)
    }
}
$candidates += @(Get-Command python.exe,python3.exe -CommandType Application -All -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source)
foreach ($candidate in $candidates) {
    if ($candidate -match '\\WindowsApps\\') { continue }
    $realExe = & $candidate -I -c "import sys; print(sys.executable) if sys.version_info >= (3, 10) else sys.exit(1)"
    if ($LASTEXITCODE -eq 0 -and $realExe) { $pythonExe = $realExe; break }
}
if (!$pythonExe) {
    $uvCommand = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($uvCommand) {
        $uvExe = $uvCommand.Source
    } else {
        switch ($env:PROCESSOR_ARCHITECTURE) {
            "AMD64" { $arch = "x86_64"; $digest = "0cdc5b38fe5a8168ed6a25814f5ba43c21d313dd3187314fccb37b7cec46e021" }
            "ARM64" { $arch = "aarch64"; $digest = "505d9e65e7692bac3ddf98c66754aa26c5050c409c184af30a881a0a72cc85e3" }
            default { throw "Unsupported architecture. Use a local Python 3.10+." }
        }
        $release = "uv-$arch-pc-windows-msvc.zip"
        $folder = Join-Path $baseDir "uv-0.13.7"
        New-Item -Path $folder -ItemType Directory -Force | Out-Null
        $file = Join-Path $folder $release
        Invoke-WebRequest "https://github.com/astral-sh/uv/releases/download/0.13.7/$release" -OutFile $file -UseBasicParsing
        if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $digest) { throw "uv checksum mismatch" }
        Expand-Archive -LiteralPath $file -DestinationPath $folder -Force
        $uvExe = Join-Path $folder "uv.exe"
    }
    $env:UV_PYTHON_INSTALL_DIR = $pythonDir
    & $uvExe python install 3.12 --no-bin --no-registry --no-config
    if ($LASTEXITCODE -ne 0) { throw "Private Python install failed" }
    $pythonExe = & $uvExe python find 3.12 --managed-python --no-project --no-config
    if ($LASTEXITCODE -ne 0 -or !$pythonExe) { throw "Private Python not found" }
}
& $pythonExe -B -X utf8 (Join-Path $PSScriptRoot "setup_skill.py") @launcherArgs
exit $LASTEXITCODE
