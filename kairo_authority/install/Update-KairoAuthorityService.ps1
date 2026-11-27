<#
.SYNOPSIS
  Refresh the installed Kairo authority's code and restart the service.

.DESCRIPTION
  Stops KairoAuthority, copies the current kairo_authority, kairo_assistant and
  entry script from the Kairo checkout into the admin-owned program folder,
  starts the service again, and runs the connection self-test as the calling
  user. Keys, run logs and the security level are not touched.
  Run from an elevated (Administrator) PowerShell; -DryRun previews.
#>
[CmdletBinding()]
param(
    [string]$SourceRoot = "",
    [string]$InstallRoot = "C:\Program Files\KairoAuthority",
    [string]$DataRoot = "C:\ProgramData\KairoAuthority",
    [string]$ServiceName = "KairoAuthority",
    [switch]$DryRun
)
$ErrorActionPreference = "Stop"

function Invoke-Step([string]$What, [scriptblock]$Action) {
    if ($DryRun) { Write-Host "[dry run] $What"; return }
    Write-Host "==> $What"
    & $Action
}

if (-not $SourceRoot) { $SourceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path }
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
           ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin -and -not $DryRun) { throw "Run this from an elevated (Administrator) PowerShell." }
if (-not (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)) {
    throw "Service $ServiceName is not installed; use Install-KairoAuthorityService.ps1."
}

Invoke-Step "Stop $ServiceName" {
    Stop-Service -Name $ServiceName -Force
    (Get-Service -Name $ServiceName).WaitForStatus("Stopped", [TimeSpan]::FromSeconds(30))
}
# The copied files inherit the program folder's locked-down access list.
foreach ($package in @("kairo_authority", "kairo_assistant")) {
    Invoke-Step "Refresh $package" {
        robocopy (Join-Path $SourceRoot $package) (Join-Path $InstallRoot "app\$package") /MIR /XD __pycache__ install /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy ($package) failed with $LASTEXITCODE" }
    }
}
Invoke-Step "Refresh the service entry script" {
    Copy-Item -LiteralPath "$SourceRoot\kairo_authority\install\kairo_authority_entry.py" `
        -Destination (Join-Path $InstallRoot "app\kairo_authority_entry.py") -Force
}
Invoke-Step "Start $ServiceName" {
    Start-Service -Name $ServiceName
    (Get-Service -Name $ServiceName).WaitForStatus("Running", [TimeSpan]::FromSeconds(60))
}
Invoke-Step "Self-test as $env:USERNAME" {
    $client = Get-Content -LiteralPath (Join-Path $DataRoot "client.json") -Raw | ConvertFrom-Json
    Start-Sleep -Seconds 2
    & (Join-Path $InstallRoot "python\python.exe") -I -B (Join-Path $InstallRoot "app\kairo_authority_entry.py") `
        selftest $client.pipe_name $client.server_sid $client.profile_sha256 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Self-test failed. Service log:"
        Get-Content -LiteralPath (Join-Path $DataRoot "logs\service.log") -Tail 40 -ErrorAction SilentlyContinue
        throw "Kairo authority self-test failed"
    }
}
