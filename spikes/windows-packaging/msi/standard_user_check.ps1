# POC best effort: install the per-user MSI as a new local account that is not an
# administrator. A silent install that needed elevation would fail. Spike code.
param(
    [Parameter(Mandatory)][string]$Msi,
    [Parameter(Mandatory)][string]$OutDir
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $OutDir | Out-Null

$name = 'tctstd'
$secret = ConvertTo-SecureString ('Tc!9' + [guid]::NewGuid().ToString('N').Substring(0, 12)) -AsPlainText -Force
New-LocalUser $name -Password $secret | Out-Null
Add-LocalGroupMember -Group 'Users' -Member $name
$credential = New-Object pscredential(".\$name", $secret)

$shared = 'C:\Users\Public\tct-poc'
New-Item -ItemType Directory -Force $shared | Out-Null
Copy-Item $Msi "$shared\telcontar.msi"
icacls $shared /grant "${name}:(OI)(CI)M" | Out-Null

$p = Start-Process msiexec.exe -Credential $credential -LoadUserProfile -WorkingDirectory $shared `
    -Wait -PassThru -ArgumentList "/i $shared\telcontar.msi /qn /norestart /l*v $shared\install.log"
$installed = Test-Path "C:\Users\$name\AppData\Local\Programs\Telcontar\tct.exe"
$admin = [bool](Get-LocalGroupMember -Group 'Administrators' | Where-Object Name -like "*\$name")
Copy-Item "$shared\install.log" (Join-Path $OutDir 'standard-user-install.log') -ErrorAction SilentlyContinue

$result = [ordered]@{
    ok = ($p.ExitCode -eq 0) -and $installed -and -not $admin
    exit_code = $p.ExitCode
    installed_in_their_profile = $installed
    account_is_administrator = $admin
}
$result | ConvertTo-Json | Tee-Object (Join-Path $OutDir 'standard-user.json')
if (-not $result.ok) { exit 1 }
