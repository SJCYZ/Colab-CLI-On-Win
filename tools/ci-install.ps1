# One complete install/uninstall cycle. Local use requires an explicit opt-in.
param(
    [Parameter(Mandatory=$true)]
    [ValidateSet("amd64","arm64")]
    [string]$Architecture,
    [switch]$LocalTest,
    [string]$UpgradeFrom
)
$ErrorActionPreference = 'Stop'
if (!$LocalTest -and ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted')) {
    throw 'Use -LocalTest to temporarily install and uninstall on this PC.'
}
if ($env:PROCESSOR_ARCHITECTURE -ne $Architecture) { throw 'Use the native architecture.' }
& "$PSScriptRoot\verify-msi.ps1" $Architecture
$package = (Resolve-Path -LiteralPath "$PSScriptRoot\..\dist\colab-win-$Architecture.msi").Path
$folder = Join-Path $env:LOCALAPPDATA 'Programs\ColabCLI'
$exe = Join-Path $folder 'colab.exe'
$installer = New-Object -ComObject WindowsInstaller.Installer
$upgradeId = '{08D2369C-0ED2-417F-A3F7-9C4CC54F7C83}'
$before = [Environment]::GetEnvironmentVariable('Path','User')
$initial = $package
if ($UpgradeFrom) { $initial = (Resolve-Path -LiteralPath $UpgradeFrom).Path }
function Test-UserPathEntry {
    $entries = [Environment]::GetEnvironmentVariable('Path','User') -split ';'
    return ($entries.TrimEnd('\') -contains $folder)
}
function Invoke-Installer([string]$Action, [string]$Target) {
    $proc = Start-Process -FilePath 'msiexec.exe' -ArgumentList @(
        $Action, ('"' + $Target + '"'), '/qn', '/norestart'
    ) -Wait -PassThru -WindowStyle Hidden
    if ($proc.ExitCode -ne 0) { throw "Windows Installer $Action returned $($proc.ExitCode)" }
}
if ((Test-Path -LiteralPath $folder) -or (Test-UserPathEntry) -or
    (Test-Path HKCU:\Software\ColabCLIWin) -or @($installer.RelatedProducts($upgradeId)).Length) {
    throw 'Unexpected pre-existing installation'
}
Invoke-Installer '/i' $initial
try {
    if (!(Test-UserPathEntry)) { throw 'Missing user PATH entry' }
    if (@($installer.RelatedProducts($upgradeId)).Length -ne 1) { throw 'Registration failed' }
    & $exe --version
    if ($UpgradeFrom) {
        $channel = [IO.Path]::ChangeExtension($package, '.json')
        $manifest = Get-Content -LiteralPath $channel -Raw | ConvertFrom-Json
        $temporaryRoot = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).Path
        $testName = 'colab-update-' + [guid]::NewGuid()
        $profile = Join-Path $temporaryRoot $testName
        $null = New-Item -ItemType Directory -Path $profile
        $oldHome = $env:USERPROFILE
        try {
            $env:USERPROFILE = $profile
            & $exe update --source $channel --install
            if ($LASTEXITCODE -ne 0) { throw 'Upgrade failed' }
            $status = Join-Path $profile ".config\colab-cli-win\updates\$($manifest.version)-$($manifest.url).exitcode"
            $deadline = [DateTime]::UtcNow.AddMinutes(6)
            while (!(Test-Path -LiteralPath $status) -and [DateTime]::UtcNow -lt $deadline) {
                Start-Sleep -Seconds 1
            }
            if ((Get-Content -LiteralPath $status -Raw).Trim() -ne '0') { throw 'MSI upgrade failed' }
            if ((& $exe --version) -notlike "*$($manifest.version)*") { throw 'Unexpected upgraded version' }
            if (@($installer.RelatedProducts($upgradeId)).Length -ne 1) { throw 'Upgrade left duplicate installations' }
            if (!(Test-UserPathEntry)) { throw 'Upgrade lost user PATH' }
            Write-Output "Upgraded to $($manifest.version)"
        } finally {
            $env:USERPROFILE = $oldHome
        }
        $testDir = Get-Item -LiteralPath $profile -Force
        if ($testDir.FullName -ne (Join-Path $temporaryRoot $testName) -or
            ($testDir.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            (Get-ChildItem -LiteralPath $profile -Recurse -Force -Attributes ReparsePoint | Select-Object -First 1)) {
            throw 'Unexpected temporary profile path'
        }
        Remove-Item -LiteralPath $testDir.FullName -Recurse -Force
    }
    & $exe doctor
    if ($LASTEXITCODE -ne 0) { throw 'Installed client failed its local checks' }
} finally {
    foreach ($product in $installer.RelatedProducts($upgradeId)) {
        Invoke-Installer '/x' $product
    }
}
if (Test-Path -LiteralPath $exe) { throw 'Uninstall left the installed executable' }
if (Test-UserPathEntry) { throw 'Uninstall left ColabCLI in the user PATH' }
if (Test-Path HKCU:\Software\ColabCLIWin) { throw 'Uninstall left the ColabCLIWin registry key' }
if (@($installer.RelatedProducts($upgradeId)).Length) { throw 'Uninstall left a registered MSI product' }
$after = [Environment]::GetEnvironmentVariable('Path','User')
if ($after -cne $before) {
    # Windows Installer may consume a trailing list separator when appending PATH.
    # Preserve the exact order, spelling and number of all actual entries.
    if (([string]$after).TrimEnd(';') -cne ([string]$before).TrimEnd(';')) {
        throw "Uninstall changed user PATH entries (length $($before.Length) -> $($after.Length))"
    }
    Write-Output "Only trailing PATH separators changed (length $($before.Length) -> $($after.Length))"
} else {
    Write-Output 'Original user PATH restored byte for byte.'
}
Write-Output 'Uninstalled. Registration cleared and original user PATH entries restored.'
