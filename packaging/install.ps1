# Installs DOME Copilot Local on Windows from the GitHub Releases of gavinf97/dome-copilot-local.
#
#   irm https://raw.githubusercontent.com/gavinf97/dome-copilot-local/main/packaging/install.ps1 | iex
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/gavinf97/dome-copilot-local/main/packaging/install.ps1))) -Version 0.1.0
#
# Unpacks the dome-copilot folder of the release into %LOCALAPPDATA%\Programs\dome-copilot-local
# and adds that folder to your PATH. The .zip is checked against the SHA256SUMS of its release
# before it is used. No administrator rights are needed.
param(
    [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Repo = "gavinf97/dome-copilot-local"

function Fail([string]$Message) {
    Write-Host "dome-copilot install: $Message" -ForegroundColor Red
    throw $Message
}

[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

if (-not [Environment]::Is64BitOperatingSystem) {
    Fail "there is only a 64-bit build, so install the wheel with pipx, as docs/install.md says"
}

$Version = $Version.Trim().TrimStart("v")
if ($Version -and $Version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+[.a-z0-9]*$') {
    Fail "the version $Version is not in the form 1.2.3"
}
if (-not $Version) {
    try {
        $latest = Invoke-RestMethod -UseBasicParsing -Headers @{ Accept = "application/vnd.github+json" } `
            -Uri "https://api.github.com/repos/$Repo/releases/latest"
    } catch {
        Fail "no published release was found at github.com/$Repo"
    }
    $Version = ([string]$latest.tag_name).TrimStart("v")
}
$Base = "https://github.com/$Repo/releases/download/v$Version"

$Work = Join-Path ([IO.Path]::GetTempPath()) ("dome-copilot-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $Work | Out-Null
try {
    Write-Host "Getting DOME Copilot Local $Version"
    $Sums = Join-Path $Work "SHA256SUMS"
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "$Base/SHA256SUMS" -OutFile $Sums
    } catch {
        Fail "release v$Version was not found, so check the version"
    }
    $Line = Get-Content $Sums | Where-Object { $_ -match '-windows-x64\.zip$' } | Select-Object -First 1
    if (-not $Line) { Fail "release v$Version has no file for Windows" }
    $Parts = $Line -split '\s+', 2
    $Expected = $Parts[0].ToLowerInvariant()
    $File = $Parts[1].TrimStart("*")
    if ($File -notmatch '^[A-Za-z0-9._-]+$') { Fail "the list of checksums has a file name that cannot be used" }

    $Download = Join-Path $Work $File
    Invoke-WebRequest -UseBasicParsing -Uri "$Base/$File" -OutFile $Download
    $Actual = (Get-FileHash -Algorithm SHA256 -Path $Download).Hash.ToLowerInvariant()
    if ($Actual -ne $Expected) { Fail "$File does not match its checksum, so it was not installed" }
    Write-Host "Checksum matches."

    $Unpacked = Join-Path $Work "unpacked"
    Expand-Archive -Path $Download -DestinationPath $Unpacked
    $Program = Join-Path $Unpacked "dome-copilot"
    if (-not (Test-Path (Join-Path $Program "dome-copilot.exe"))) { Fail "$File does not hold dome-copilot.exe" }

    # The folder of an earlier version is replaced whole, so no old file is left behind.
    $Target = Join-Path $env:LOCALAPPDATA "Programs\dome-copilot-local"
    if (Test-Path $Target) {
        try { Remove-Item -Recurse -Force -Path $Target } catch { Fail "stop DOME Copilot first, because its folder is in use" }
    }
    New-Item -ItemType Directory -Force -Path (Split-Path $Target) | Out-Null
    Move-Item -Path $Program -Destination $Target

    $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $Entries = @($UserPath -split ";" | Where-Object { $_ })
    if ($Entries -notcontains $Target) {
        [Environment]::SetEnvironmentVariable("Path", (($Entries + $Target) -join ";"), "User")
        Write-Host "Added $Target to your PATH. Open a new terminal to use it."
    }
    Write-Host "Installed. Start it with: dome-copilot serve"
} finally {
    Remove-Item -Recurse -Force -Path $Work -ErrorAction SilentlyContinue
}
