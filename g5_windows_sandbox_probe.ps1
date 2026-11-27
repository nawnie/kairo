# Run from an elevated PowerShell prompt. This probe changes no ACLs or accounts.
$ErrorActionPreference = 'Stop'
$root = Join-Path ([IO.Path]::GetTempPath()) ('kairo-g5-sandbox-' + [guid]::NewGuid().ToString('N'))
$public = Join-Path $root 'public'
$out = Join-Path $root 'out'
New-Item -ItemType Directory -Path $public,$out | Out-Null
Set-Content -LiteralPath (Join-Path $public 'public_marker.txt') -Value 'public-only-marker' -NoNewline
$guest = @'
$ErrorActionPreference = 'Stop'
$publicVisible = Test-Path 'C:\KairoPublic\public_marker.txt'
$privateRootVisible = Test-Path 'C:\KairoPrivate'
$result = [ordered]@{
  schema = 'kairo.g5.windows_sandbox.probe.v1'
  public_marker_visible = $publicVisible
  private_mount_visible = $privateRootVisible
  os_filesystem_isolation_verified = ($publicVisible -and -not $privateRootVisible)
  promotion_authorized = $false
  finding = 'Capability probe only: no Kairo learner or private target was mounted.'
}
$result | ConvertTo-Json | Set-Content -LiteralPath 'C:\KairoOut\RESULT.json'
'@ 
Set-Content -LiteralPath (Join-Path $public 'guest_probe.ps1') -Value $guest
$wsb = Join-Path $root 'probe.wsb'
$xml = @"
<Configuration>
  <MappedFolders>
    <MappedFolder>
      <HostFolder>$public</HostFolder>
      <SandboxFolder>C:\KairoPublic</SandboxFolder>
      <ReadOnly>true</ReadOnly>
    </MappedFolder>
    <MappedFolder>
      <HostFolder>$out</HostFolder>
      <SandboxFolder>C:\KairoOut</SandboxFolder>
      <ReadOnly>false</ReadOnly>
    </MappedFolder>
  </MappedFolders>
  <LogonCommand>
    <Command>powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\KairoPublic\guest_probe.ps1</Command>
  </LogonCommand>
</Configuration>
"@
Set-Content -LiteralPath $wsb -Value $xml
$proc = Start-Process -FilePath "$env:WINDIR\System32\WindowsSandbox.exe" -ArgumentList $wsb -PassThru -Wait
$resultPath = Join-Path $out 'RESULT.json'
# Windows Sandbox can return from the host process before the mapped output
# handle has flushed the guest receipt. Poll the disposable output briefly so
# a valid guest run is not misclassified as an operational failure.
for ($attempt = 0; $attempt -lt 30 -and -not (Test-Path -LiteralPath $resultPath); $attempt++) {
  Start-Sleep -Milliseconds 250
}
if (-not (Test-Path -LiteralPath $resultPath)) { throw "Sandbox exited with code $($proc.ExitCode) without producing $resultPath" }
$result = Get-Content -LiteralPath $resultPath -Raw | ConvertFrom-Json
[pscustomobject]@{ sandbox_exit_code=$proc.ExitCode; result=$result; host_probe_root=$root } | ConvertTo-Json -Depth 6
