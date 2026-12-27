# Inspect MSI tables without registering an application or modifying PATH.
param(
    [Parameter(Mandatory=$true)]
    [ValidateSet("amd64","arm64")]
    [string]$Architecture
)
$ErrorActionPreference = "Stop"
$directory = Join-Path $PSScriptRoot '..\dist'
$manifest = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $directory "colab-win-$Architecture.json") | ConvertFrom-Json
if ($manifest.arch -ne $Architecture -or $manifest.url -ne "colab-win-$Architecture.msi") {
    throw "Unexpected manifest metadata"
}
$file = (Resolve-Path -LiteralPath (Join-Path $directory $manifest.url)).Path
if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $manifest.sha256) {
    throw "MSI checksum mismatch"
}
$installer = New-Object -ComObject WindowsInstaller.Installer
$database = $installer.OpenDatabase($file, 0)
function Get-InstallerValue([string]$Query) {
    $view = $database.OpenView($Query)
    $null = $view.Execute()
    try {
        $record = $view.Fetch()
        if ($null -eq $record) { throw "Missing MSI entry $Query" }
        return $record.StringData(1)
    } finally {
        $null = $view.Close()
    }
}
$version = Get-InstallerValue 'SELECT `Value` FROM `Property` WHERE `Property` = ''ProductVersion'''
$path = Get-InstallerValue 'SELECT `Value` FROM `Environment` WHERE `Environment` = ''PathEntry'''
$folder = Get-InstallerValue 'SELECT `DefaultDir` FROM `Directory` WHERE `Directory` = ''INSTALLFOLDER'''
$exe = Get-InstallerValue 'SELECT `FileName` FROM `File` WHERE `FileName` = ''colab.exe'''
$summary = $database.SummaryInformation(0)
$template = $summary.Property(7)
$expected = if ($Architecture -eq 'amd64') { 'x64' } else { 'Arm64' }
if ($template.Split(';')[0] -ne $expected -or $folder -ne 'ColabCLI' -or $path -ne '[~];[INSTALLFOLDER]') {
    throw "Unexpected MSI tables for $template $folder $path"
}
Write-Output "Verified MSI $version $template $folder $exe and user PATH"
