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

function Install-AsUser([string]$Log) {
    $p = Start-Process msiexec.exe -Credential $credential -LoadUserProfile -WorkingDirectory $shared `
        -Wait -PassThru -ArgumentList "/i $shared\telcontar.msi /qn /norestart /l*v $shared\$Log.log"
    Copy-Item "$shared\$Log.log" (Join-Path $OutDir "standard-user-$Log.log") -ErrorAction SilentlyContinue
    [ordered]@{
        exit_code = $p.ExitCode
        installed_in_their_profile = Test-Path "C:\Users\$name\AppData\Local\Programs\Telcontar\tct.exe"
    }
}

$policyKey = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\Installer'
$policy = (Get-ItemProperty $policyKey -ErrorAction SilentlyContinue).DisableMSI
$result = [ordered]@{
    ok = $false
    account_is_administrator = [bool](Get-LocalGroupMember -Group 'Administrators' |
        Where-Object Name -like "*\$name")
    disable_msi_policy_on_machine = $policy
    as_the_machine_is = Install-AsUser 'install'
}

# 1625 means "forbidden by system policy". On this disposable CI machine only, allow Windows
# Installer and try again: it tells a policy refusal apart from a fault in the package.
if ($result.as_the_machine_is.exit_code -eq 1625 -and $env:GITHUB_ACTIONS -eq 'true') {
    New-Item $policyKey -Force -ErrorAction SilentlyContinue | Out-Null
    Set-ItemProperty $policyKey -Name DisableMSI -Value 0 -Type DWord
    $result.with_disable_msi_0 = Install-AsUser 'install-allowed'
}

$last = if ($result.Contains('with_disable_msi_0')) { $result.with_disable_msi_0 } else { $result.as_the_machine_is }
$result.ok = ($last.exit_code -eq 0) -and $last.installed_in_their_profile -and -not $result.account_is_administrator
$result | ConvertTo-Json -Depth 3 | Tee-Object (Join-Path $OutDir 'standard-user.json')
if (-not $result.ok) { exit 1 }
