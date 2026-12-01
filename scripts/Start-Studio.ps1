# Windows PowerShell 5.1 and PowerShell 7. Keep this file ASCII for both hosts.
[CmdletBinding()]
param(
    [ValidateRange(1, 65535)][int]$Port = 8765,
    [switch]$NoBuild,
    [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$target = 'x86_64-pc-windows-msvc'
$buildRoot = Join-Path $repo 'target\windows'
$exe = Join-Path $buildRoot "$target\release\controller-music.exe"
try {
    if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem) {
        throw 'This launcher requires 64-bit Windows.'
    }
    Push-Location -LiteralPath $repo
    try {
        if (-not $NoBuild) {
            # Also find rustup immediately after installation, before PATH refresh.
            $cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE '.cargo' }
            $env:PATH = (Join-Path $cargoHome 'bin') + ';' + $env:PATH
            if (-not (Get-Command cargo.exe -ErrorAction SilentlyContinue)) {
                throw 'Install Rust from https://rust-lang.org/install and the Visual Studio C++ build tools, then run Start-Studio.cmd again. See README.md.'
            }
            if (Get-Command rustup.exe -ErrorAction SilentlyContinue) {
                & rustup.exe target add $target
                if ($LASTEXITCODE -ne 0) { throw 'Could not install the Windows x64 Rust target.' }
            }
            & cargo.exe build --locked --release --target $target --target-dir $buildRoot
            if ($LASTEXITCODE -ne 0) {
                throw 'Build failed. Check the error above; MSVC requires Visual Studio C++ build tools and a Windows SDK.'
            }
        }
        if (-not (Test-Path -LiteralPath $exe)) {
            throw 'The executable is missing. Run Start-Studio.cmd without -NoBuild first.'
        }
        if (-not (Test-Path -LiteralPath (Join-Path (Split-Path $exe) 'hidapi.dll')) -and -not $env:CONTROLLER_MUSIC_HIDAPI) {
            Write-Host 'PC preview is ready. For Joy-Con playback, run Setup-JoyCon.cmd once.'
        }
        Write-Host "Studio: http://127.0.0.1:$Port  (Ctrl+C to stop)"
        $studioArgs = @('studio', "$Port")
        if (-not $NoBrowser) { $studioArgs += '--open' }
        & $exe @studioArgs
        $result = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    exit $result
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
