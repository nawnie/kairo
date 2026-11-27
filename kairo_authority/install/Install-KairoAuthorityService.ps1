<#
.SYNOPSIS
  Install Kairo's authority process as a Windows service running under the
  virtual service account NT SERVICE\KairoAuthority (the "maximum" level).

.DESCRIPTION
  What this script does, in order:
    1. Copies this PC's Python 3.12 and Kairo's two packages (kairo_authority,
       kairo_assistant) into C:\Program Files\KairoAuthority. Only
       administrators can change that copy, so no program running as a normal
       user can alter the code the service runs.
    2. Creates C:\ProgramData\KairoAuthority for the service's keys, run logs
       and service log. Only the service account (plus SYSTEM and
       Administrators) can read or write it.
    3. Saves the chosen security level for the service and for the calling user.
    4. Registers the Windows service "KairoAuthority" running as
       NT SERVICE\KairoAuthority (no password exists for this account), with
       automatic start and restart-on-failure.
    5. Publishes client.json (pipe name, service account SID, profile
       fingerprint) so Kairo clients connect only to this exact service.
    6. Starts the service and runs a connection self-test as the calling user.

  Run it from an elevated (Administrator) PowerShell. Use -DryRun first to see
  every action without changing anything (no elevation needed for -DryRun).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File Install-KairoAuthorityService.ps1 -DryRun
  powershell -ExecutionPolicy Bypass -File Install-KairoAuthorityService.ps1
#>
[CmdletBinding()]
param(
    [string]$SourceRoot = "",
    [string]$PythonHome = "",
    [string]$InstallRoot = "C:\Program Files\KairoAuthority",
    [string]$DataRoot = "C:\ProgramData\KairoAuthority",
    [string]$ServiceName = "KairoAuthority",
    [string]$PipeName = "\\.\pipe\kairo-authority",
    [string]$CallerSid = ([System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value),
    [ValidateSet("maximum", "strict", "standard")][string]$Level = "maximum",
    [ValidateSet("", "cng_tpm", "cng_software", "dpapi_user")][string]$KeyProtection = "",
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

# ---------------------------------------------------------------------------
# Section: helpers - every change goes through Invoke-Step so -DryRun is exact
# ---------------------------------------------------------------------------

function Invoke-Step([string]$What, [scriptblock]$Action) {
    if ($DryRun) { Write-Host "[dry run] $What"; return }
    Write-Host "==> $What"
    & $Action
}

function Assert-NativeOk([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What failed with exit code $LASTEXITCODE" }
}

# ---------------------------------------------------------------------------
# Section: preconditions (these run in dry-run mode too)
# ---------------------------------------------------------------------------

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
           ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin -and -not $DryRun) {
    throw "Run this from an elevated (Administrator) PowerShell, or add -DryRun to preview."
}
if (-not $SourceRoot) {
    # Windows PowerShell 5.1 does not set $PSScriptRoot inside param() defaults.
    $SourceRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
}
if (-not $PythonHome) {
    $PythonHome = (& py -3.12 -c "import sys; print(sys.base_prefix)").Trim()
}
foreach ($path in @("$PythonHome\python.exe", "$SourceRoot\kairo_authority", "$SourceRoot\kairo_assistant",
                    "$SourceRoot\kairo_authority\install\kairo_authority_entry.py")) {
    if (-not (Test-Path -LiteralPath $path)) { throw "Missing required source: $path" }
}
if (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) {
    throw "Service $ServiceName already exists. Run Uninstall-KairoAuthorityService.ps1 first."
}
$serviceAccount = "NT SERVICE\$ServiceName"
$sidText = (& sc.exe showsid $ServiceName) -join "`n"
if ($sidText -notmatch "SERVICE SID:\s*(S-1-5-80-[0-9-]+)") { throw "Could not compute the service SID" }
$serviceSid = $Matches[1]
$py = Join-Path $InstallRoot "python\python.exe"
$entry = Join-Path $InstallRoot "app\kairo_authority_entry.py"
$serviceProfile = Join-Path $DataRoot "security_profile.json"
$userProfile = Join-Path $env:LOCALAPPDATA "Kairo\security_profile.json"
$featureArgs = @()
if ($KeyProtection) { $featureArgs = @("--feature", "key_protection=$KeyProtection") }

Write-Host "Kairo authority service install plan"
Write-Host "  Python source : $PythonHome"
Write-Host "  Kairo source  : $SourceRoot"
Write-Host "  Program copy  : $InstallRoot"
Write-Host "  Data folder   : $DataRoot"
Write-Host "  Service       : $ServiceName as $serviceAccount ($serviceSid)"
Write-Host "  Pipe          : $PipeName"
Write-Host "  Allowed caller: $CallerSid"
Write-Host "  Level         : $Level $(if ($KeyProtection) { "(key_protection=$KeyProtection)" })"

# ---------------------------------------------------------------------------
# Section: 1. admin-owned copy of Python and Kairo
# ---------------------------------------------------------------------------

Invoke-Step "Copy Python 3.12 to $InstallRoot\python" {
    robocopy $PythonHome (Join-Path $InstallRoot "python") /MIR /XD __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy (python) failed with $LASTEXITCODE" }
}
foreach ($package in @("kairo_authority", "kairo_assistant")) {
    Invoke-Step "Copy $package to $InstallRoot\app\$package" {
        robocopy (Join-Path $SourceRoot $package) (Join-Path $InstallRoot "app\$package") /MIR /XD __pycache__ install /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy ($package) failed with $LASTEXITCODE" }
    }
}
Invoke-Step "Copy the service entry script" {
    Copy-Item -LiteralPath "$SourceRoot\kairo_authority\install\kairo_authority_entry.py" -Destination $entry -Force
}

# ---------------------------------------------------------------------------
# Section: 2-3. data folder and security levels
# ---------------------------------------------------------------------------

Invoke-Step "Create $DataRoot\{keys,runs,logs}" {
    foreach ($sub in @("keys", "runs", "logs")) { New-Item -ItemType Directory -Force -Path (Join-Path $DataRoot $sub) | Out-Null }
}
Invoke-Step "Save the service's security level ($Level) to $serviceProfile" {
    & $py -I -B $entry configure --profile $serviceProfile set $Level @featureArgs
    Assert-NativeOk "configure (service profile)"
}
Invoke-Step "Save the same level for $env:USERNAME so Kairo clients use the service" {
    & $py -I -B $entry configure --profile $userProfile set $Level @featureArgs
    Assert-NativeOk "configure (user profile)"
}

# ---------------------------------------------------------------------------
# Section: 4. the Windows service under its virtual account
# ---------------------------------------------------------------------------

$binaryPath = "`"$py`" -I -B `"$entry`" service --service-name $ServiceName --profile `"$serviceProfile`" " +
              "--key-directory `"$DataRoot\keys`" --run-directory `"$DataRoot\runs`" --pipe-name $PipeName " +
              "--allow-sid $CallerSid --session any_local_session --log-file `"$DataRoot\logs\service.log`""
Invoke-Step "Register service $ServiceName" {
    New-Service -Name $ServiceName -BinaryPathName $binaryPath -DisplayName "Kairo Authority" `
        -Description "Kairo's decision authority: keys, run logs and step decisions (maximum security level)." `
        -StartupType Automatic | Out-Null
}
Invoke-Step "Run $ServiceName as $serviceAccount (virtual account, no password)" {
    & sc.exe config $ServiceName obj= $serviceAccount | Out-Null; Assert-NativeOk "sc config obj"
    & sc.exe sidtype $ServiceName unrestricted | Out-Null; Assert-NativeOk "sc sidtype"
    & sc.exe failure $ServiceName reset= 86400 actions= restart/60000/restart/60000// | Out-Null; Assert-NativeOk "sc failure"
}

# ---------------------------------------------------------------------------
# Section: access lists - code read-only for everyone but admins; data only
# for the service account
# ---------------------------------------------------------------------------

Invoke-Step "Lock $InstallRoot (admins write; service and users read)" {
    & icacls $InstallRoot /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" `
        "*S-1-5-32-545:(OI)(CI)RX" "*${serviceSid}:(OI)(CI)RX" | Out-Null
    Assert-NativeOk "icacls install root"
}
Invoke-Step "Lock $DataRoot (service account only; users may read client.json)" {
    & icacls $DataRoot /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" `
        "*${serviceSid}:(OI)(CI)M" "*S-1-5-32-545:(RX)" | Out-Null
    Assert-NativeOk "icacls data root"
}

# ---------------------------------------------------------------------------
# Section: 5. client.json - how clients find and authenticate the service
# ---------------------------------------------------------------------------

Invoke-Step "Publish $DataRoot\client.json" {
    $fingerprint = (& $py -I -B $entry fingerprint $serviceProfile).Trim()
    Assert-NativeOk "fingerprint"
    $client = [ordered]@{ schema = "kairo.authority.service-client.v1"; service_name = $ServiceName;
                          pipe_name = $PipeName; server_sid = $serviceSid; profile_sha256 = $fingerprint }
    $client | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $DataRoot "client.json") -Encoding UTF8
    & icacls (Join-Path $DataRoot "client.json") /grant "*S-1-5-32-545:R" | Out-Null
    Assert-NativeOk "icacls client.json"
}

# ---------------------------------------------------------------------------
# Section: 6. start and self-test
# ---------------------------------------------------------------------------

Invoke-Step "Start $ServiceName and wait until it is running" {
    Start-Service -Name $ServiceName
    (Get-Service -Name $ServiceName).WaitForStatus("Running", [TimeSpan]::FromSeconds(60))
}
Invoke-Step "Self-test: connect as $env:USERNAME and check account and level" {
    $fingerprint = (Get-Content -LiteralPath (Join-Path $DataRoot "client.json") -Raw | ConvertFrom-Json).profile_sha256
    Start-Sleep -Seconds 2
    & $py -I -B $entry selftest $PipeName $serviceSid $fingerprint
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Self-test failed. Service log:"
        Get-Content -LiteralPath (Join-Path $DataRoot "logs\service.log") -Tail 40 -ErrorAction SilentlyContinue
        throw "Kairo authority self-test failed"
    }
}
Write-Host "Done. Kairo clients at the '$Level' level now use the $ServiceName service."
