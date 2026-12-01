# Downloads only the pinned official HIDAPI binary, never an installer script.
[CmdletBinding()]
param(
    [string]$Destination = (Join-Path (Split-Path -Parent $PSScriptRoot) 'target\windows\x86_64-pc-windows-msvc\release')
)
$ErrorActionPreference = 'Stop'
$release = 'hidapi-0.15.0'
$temp = Join-Path ([IO.Path]::GetTempPath()) ('controller-music-hidapi-' + [guid]::NewGuid())
try {
    if ($env:OS -ne 'Windows_NT') { throw 'Run this script on Windows.' }
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    New-Item -ItemType Directory -Path $temp | Out-Null
    $archive = Join-Path $temp 'hidapi-win.zip'
    $url = "https://github.com/libusb/hidapi/releases/download/$release/hidapi-win.zip"
    Write-Host "Downloading $url"
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $archive
    Expand-Archive -LiteralPath $archive -DestinationPath (Join-Path $temp 'expanded')
    # Check the PE machine field rather than depending on the ZIP's folder names.
    $dllCandidates = @(Get-ChildItem -LiteralPath (Join-Path $temp 'expanded') -Recurse -Filter hidapi.dll | Where-Object {
        $bytes = [IO.File]::ReadAllBytes($_.FullName)
        if ($bytes.Length -lt 64 -or [BitConverter]::ToUInt16($bytes, 0) -ne 0x5a4d) { return $false }
        $pe = [BitConverter]::ToInt32($bytes, 0x3c)
        return $pe -ge 0 -and $pe -le ($bytes.Length - 6) -and
            [BitConverter]::ToUInt32($bytes, $pe) -eq 0x4550 -and
            [BitConverter]::ToUInt16($bytes, $pe + 4) -eq 0x8664
    })
    if ($dllCandidates.Count -ne 1) { throw "Expected one Windows x64 hidapi.dll, found $($dllCandidates.Count). No DLL installed." }
    $license = Join-Path $temp 'HIDAPI-LICENSE.txt'
    Invoke-WebRequest -UseBasicParsing -Uri "https://raw.githubusercontent.com/libusb/hidapi/$release/LICENSE-bsd.txt" -OutFile $license
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    Copy-Item -LiteralPath $license -Destination $Destination -Force
    Copy-Item -LiteralPath $dllCandidates[0].FullName -Destination (Join-Path $Destination 'hidapi.dll') -Force
    # Keep upstream attribution with redistributed binaries when included in the archive.
    Get-ChildItem -LiteralPath (Join-Path $temp 'expanded') -Recurse -File |
        Where-Object { $_.Name -match '^(LICENSE|COPYING)' } |
        ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $Destination -Force }
    Write-Host "Installed $release (x64) in $Destination"
    Write-Host 'Pair Joy-Con in Windows Bluetooth settings, then use the Studio device scan.'
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Recurse -Force }
}
