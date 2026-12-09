# Install TigerPet for the current user (Windows 10/11, PowerShell 5+). No administrator rights needed.
#
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/OWNER/REPO/main/install/install.ps1)))
#   .\install.ps1 -Uninstall
#
# Parameters: -Repo owner/repo   -Url <direct link or local path of the zip>   -Prefix <install folder>   -NoStart

param(
    [string]$Repo = "pobtumtangs-crypto/desktop-pet",
    [string]$Url = "",
    [string]$Prefix = (Join-Path $env:LOCALAPPDATA "TigerPet"),
    [switch]$Uninstall,
    [switch]$NoStart
)
$ErrorActionPreference = "Stop"
$startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$shortcut = Join-Path $startMenu "TigerPet.lnk"

if ($Uninstall) {
    Get-Process TigerPet -ErrorAction SilentlyContinue | Stop-Process -Force
    Remove-Item -Recurse -Force $Prefix -ErrorAction SilentlyContinue
    Remove-Item -Force $shortcut -ErrorAction SilentlyContinue
    Write-Host "TigerPet removed. Your settings are left in $env:APPDATA\TigerPet (delete the folder to remove them)."
    return
}

if (-not [Environment]::Is64BitOperatingSystem) { throw "TigerPet is only built for 64-bit Windows." }
if (-not $Url) { $Url = "https://github.com/$Repo/releases/latest/download/TigerPet-windows-x64.zip" }

$tmp = Join-Path ([IO.Path]::GetTempPath()) ("tigerpet-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
    $zip = Join-Path $tmp "TigerPet.zip"
    try {
        if (Test-Path -LiteralPath $Url) {
            Write-Host "Using local package $Url"
            Copy-Item -LiteralPath $Url -Destination $zip
        } else {
            Write-Host "Downloading $Url"
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            $ProgressPreference = "SilentlyContinue"
            Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $zip
        }
    } catch {
        throw "Download failed ($($_.Exception.Message)). Is there a published release for $Repo? (A private repository or a draft release cannot be downloaded without signing in.)"
    }
    Get-Process TigerPet -ErrorAction SilentlyContinue | Stop-Process -Force
    New-Item -ItemType Directory -Force -Path $Prefix | Out-Null
    Expand-Archive -Path $zip -DestinationPath $Prefix -Force
    $exe = Join-Path $Prefix "TigerPet.exe"
    if (-not (Test-Path $exe)) { throw "The package does not contain TigerPet.exe" }

    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut($shortcut)
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = $Prefix
    $lnk.Description = "A tiny pet that lives on your desktop"
    $lnk.Save()

    Write-Host "Installed to $Prefix and added a Start menu entry."
    Write-Host "The app is unsigned (docs/SIGNING.md): if SmartScreen warns, choose More info > Run anyway."
    if (-not $NoStart) { Start-Process $exe }
} finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
