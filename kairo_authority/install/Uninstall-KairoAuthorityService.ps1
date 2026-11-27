<#
.SYNOPSIS
  Remove the KairoAuthority Windows service and its program copy.

.DESCRIPTION
  Stops and deletes the service, removes C:\Program Files\KairoAuthority and
  client.json. The data folder (signing keys, run logs, service log) is KEPT
  unless -RemoveKeysAndLogs is given, because deleting signing keys cannot be
  undone. Prefer revoking keys (configure revoke) over deleting them.
  Use -DryRun to preview.
#>
[CmdletBinding()]
param(
    [string]$InstallRoot = "C:\Program Files\KairoAuthority",
    [string]$DataRoot = "C:\ProgramData\KairoAuthority",
    [string]$ServiceName = "KairoAuthority",
    [switch]$RemoveKeysAndLogs,
    [switch]$DryRun
)
$ErrorActionPreference = "Stop"

function Invoke-Step([string]$What, [scriptblock]$Action) {
    if ($DryRun) { Write-Host "[dry run] $What"; return }
    Write-Host "==> $What"
    & $Action
}

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
           ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin -and -not $DryRun) { throw "Run this from an elevated (Administrator) PowerShell." }

if (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) {
    Invoke-Step "Stop and delete service $ServiceName" {
        Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
        & sc.exe delete $ServiceName | Out-Null
    }
} else {
    Write-Host "Service $ServiceName is not installed."
}
Invoke-Step "Remove program copy $InstallRoot" {
    if (Test-Path -LiteralPath $InstallRoot) { Remove-Item -LiteralPath $InstallRoot -Recurse -Force }
}
Invoke-Step "Remove $DataRoot\client.json (clients stop looking for the service)" {
    Remove-Item -LiteralPath (Join-Path $DataRoot "client.json") -Force -ErrorAction SilentlyContinue
}
if ($RemoveKeysAndLogs) {
    Invoke-Step "PERMANENTLY delete $DataRoot (signing keys, run logs, service log)" {
        Remove-Item -LiteralPath $DataRoot -Recurse -Force
    }
} else {
    Write-Host "Kept $DataRoot (keys and logs). Pass -RemoveKeysAndLogs to delete it permanently."
}
