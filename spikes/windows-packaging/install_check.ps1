# POC-7: install, probe and uninstall one test MSIX. Windows PowerShell 5.1, ASCII.
#
#   powershell -ExecutionPolicy Bypass -File install_check.ps1 -Phase <phase> -Variant <A|B>
#
# Phases:
#   TrustCert    (admin)  trust the public test certificate
#   Cleanup               remove the files and registry keys that this test creates
#   Prepare               create an AppData file BEFORE install
#   Install               install the package for the current user
#   Check                 PATH alias, tct --version, registry verb and AppData writes
#   Uninstall             remove the package and record what is left
#   UntrustCert  (admin)  remove the test certificate
#   All          (admin, CI)  TrustCert, both variants end to end, UntrustCert
#
# Each phase writes <OutDir>\<variant>-<phase>.json. Exit code 1 = a phase failed.
# Virtualization findings are observations, not failures.
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('TrustCert', 'Cleanup', 'Prepare', 'Install', 'Check', 'Uninstall', 'UntrustCert', 'All')]
    [string]$Phase,
    [ValidateSet('A', 'B')][string]$Variant = 'A',
    [string]$PackageDir = $PSScriptRoot,
    [string]$OutDir = (Join-Path $env:USERPROFILE 'telcontar-poc-results')
)

$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$verbKeys = @(
    'HKCU:\Software\Classes\Directory\shell\TelcontarPoc',
    'HKCU:\Software\Classes\Directory\Background\shell\TelcontarPoc'
)
$cfgDir = Join-Path $env:APPDATA 'TelcontarPocCfg'
$existing = Join-Path $cfgDir 'existing.json'
$testPaths = @(
    $cfgDir,
    (Join-Path $env:APPDATA 'TelcontarPocNew'),
    (Join-Path $env:LOCALAPPDATA 'TelcontarPocNew'),
    (Join-Path $env:USERPROFILE '.telcontar-poc'),
    (Join-Path $env:USERPROFILE 'telcontar-poc-clicked.txt')
)
$aliasDir = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps'

function Get-SessionInfo {
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object System.Security.Principal.WindowsPrincipal($identity)
    $os = [System.Environment]::OSVersion.Version
    $product = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion')
    return [ordered]@{
        user                   = $identity.Name
        elevated               = $principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)
        in_administrators      = [bool]((& whoami.exe /groups) -match 'S-1-5-32-544')
        os_version             = $os.ToString()
        os_product             = $product.ProductName
        os_display_version     = $product.DisplayVersion
        powershell             = $PSVersionTable.PSVersion.ToString()
        userpath_has_windowsapps = ([string][System.Environment]::GetEnvironmentVariable('Path', 'User')) -like '*Microsoft\WindowsApps*'
    }
}

function Invoke-Exe([string]$exe, [string[]]$arguments) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = (& $exe @arguments 2>&1 | Out-String).Trim()
        return [ordered]@{ exit_code = $LASTEXITCODE; output = $output }
    }
    catch {
        return [ordered]@{ exit_code = $null; output = "could not start: $($_.Exception.Message)" }
    }
    finally {
        $ErrorActionPreference = $previous
    }
}

function Get-OutsideView {
    # What a process OUTSIDE the package sees (this script is one).
    $verbs = [ordered]@{}
    foreach ($key in $verbKeys) {
        $command = $null
        if (Test-Path "$key\command") { $command = (Get-ItemProperty "$key\command").'(default)' }
        $verbs[$key] = [ordered]@{ exists = (Test-Path $key); command = $command }
    }
    $files = [ordered]@{}
    foreach ($file in @(
            $existing,
            (Join-Path $cfgDir 'new-in-existing-dir.json'),
            (Join-Path $env:APPDATA 'TelcontarPocNew\new.json'),
            (Join-Path $env:LOCALAPPDATA 'TelcontarPocNew\new.json'),
            (Join-Path $env:USERPROFILE '.telcontar-poc\new.json'))) {
        $content = $null
        if (Test-Path $file) { $content = [string](Get-Content -Raw -Path $file) }
        $files[$file] = [ordered]@{ exists = (Test-Path $file); content = $content }
    }
    return [ordered]@{ registry_verbs = $verbs; files = $files }
}

function Get-PrivateStore([string]$familyName) {
    # The per-package copy-on-write location that MSIX removes at uninstall.
    $root = Join-Path $env:LOCALAPPDATA "Packages\$familyName"
    $files = @()
    $cache = Join-Path $root 'LocalCache'
    if (Test-Path $cache) {
        $files = @(Get-ChildItem -Recurse -File -Path $cache -ErrorAction SilentlyContinue |
                Where-Object { $_.FullName.Substring($cache.Length) -match 'TelcontarPoc|telcontar-poc' } |
                ForEach-Object { $_.FullName })
    }
    return [ordered]@{
        root           = $root
        root_exists    = (Test-Path $root)
        private_files  = $files
        private_hive   = (Test-Path (Join-Path $root 'SystemAppData\Helium\User.dat'))
    }
}

function Invoke-Phase([string]$name, [string]$v) {
    $packageName = "TelcontarPoc.$v"
    $result = [ordered]@{
        phase = $name; variant = $v; time_utc = (Get-Date).ToUniversalTime().ToString('o')
        ok = $false; error = $null; session = $null; data = [ordered]@{}
    }
    try {
        $result.session = Get-SessionInfo
        switch ($name) {
            'TrustCert' {
                if (-not $result.session.elevated) { throw 'TrustCert needs an elevated (admin) PowerShell' }
                $imported = Import-Certificate -FilePath (Join-Path $PackageDir 'telcontar-poc-test.cer') `
                    -CertStoreLocation 'Cert:\LocalMachine\TrustedPeople'
                $result.data.thumbprint = $imported.Thumbprint
            }
            'UntrustCert' {
                if (-not $result.session.elevated) { throw 'UntrustCert needs an elevated (admin) PowerShell' }
                $found = @(Get-ChildItem 'Cert:\LocalMachine\TrustedPeople' |
                        Where-Object { $_.Subject -eq 'CN=Telcontar POC Test' })
                $found | Remove-Item
                $result.data.removed = $found.Count
            }
            'Cleanup' {
                $removed = @()
                foreach ($path in ($verbKeys + $testPaths)) {
                    if (Test-Path $path) { Remove-Item -Recurse -Force -Path $path; $removed += $path }
                }
                $result.data.removed = $removed
            }
            'Prepare' {
                New-Item -ItemType Directory -Force -Path $cfgDir | Out-Null
                Set-Content -Path $existing -Value '{"created_by": "prepare"}' -Encoding Ascii
                $result.data.before = Get-OutsideView
            }
            'Install' {
                $others = @(Get-AppxPackage -Name 'TelcontarPoc.*' | ForEach-Object { $_.Name })
                if ($others.Count -gt 0) { throw "uninstall first: $($others -join ', ')" }
                $msix = (Resolve-Path (Join-Path $PackageDir "telcontar-poc-$v.msix")).Path
                $started = Get-Date
                Add-AppxPackage -Path $msix
                $result.data.install_seconds = [math]::Round(((Get-Date) - $started).TotalSeconds, 1)
                $package = Get-AppxPackage -Name $packageName
                if (-not $package) { throw 'Add-AppxPackage returned but the package is not listed' }
                $result.data.package_full_name = $package.PackageFullName
                $result.data.package_family_name = $package.PackageFamilyName
                $result.data.install_location = $package.InstallLocation
            }
            'Check' {
                $package = Get-AppxPackage -Name $packageName
                if (-not $package) { throw "$packageName is not installed" }
                $tct = Join-Path $aliasDir 'tct.exe'
                $probe = Join-Path $aliasDir 'tct-probe.exe'
                $result.data.alias_tct_exists = (Test-Path $tct)
                $result.data.alias_probe_exists = (Test-Path $probe)
                $result.data.where_tct = Invoke-Exe 'where.exe' @('tct')
                # By name, so PATH resolution is what is tested.
                $result.data.tct_version = Invoke-Exe 'tct' @('--version')
                $probeOut = Join-Path $OutDir "$v-probe-inside.json"
                if (Test-Path $probeOut) { Remove-Item -Force $probeOut }
                $result.data.probe_run = Invoke-Exe $probe @('write', '--out', $probeOut)
                if (Test-Path $probeOut) {
                    $result.data.inside_view = Get-Content -Raw $probeOut | ConvertFrom-Json
                }
                $result.data.outside_view = Get-OutsideView
                $result.data.private_store = Get-PrivateStore $package.PackageFamilyName
                if (-not $result.data.alias_tct_exists) { throw 'tct.exe alias not created' }
                if ($result.data.tct_version.exit_code -ne 0 -or
                    $result.data.tct_version.output -notmatch 'telcontar \d') {
                    throw 'tct --version failed'
                }
                if (-not $result.data.inside_view) { throw 'the probe wrote no report' }
            }
            'Uninstall' {
                $package = Get-AppxPackage -Name $packageName
                if (-not $package) { throw "$packageName is not installed" }
                $familyName = $package.PackageFamilyName
                $location = $package.InstallLocation
                Remove-AppxPackage -Package $package.PackageFullName
                Start-Sleep -Seconds 5
                $result.data.still_listed = [bool](Get-AppxPackage -Name $packageName)
                $result.data.alias_tct_left = (Test-Path (Join-Path $aliasDir 'tct.exe'))
                $result.data.alias_probe_left = (Test-Path (Join-Path $aliasDir 'tct-probe.exe'))
                $result.data.install_location_left = (Test-Path $location)
                $result.data.private_store = Get-PrivateStore $familyName
                $result.data.outside_view = Get-OutsideView
                if ($result.data.still_listed) { throw 'package still listed after removal' }
            }
        }
        $result.ok = $true
    }
    catch {
        $result.error = $_.Exception.Message
        Write-Host "FAILED $v $name : $($result.error)"
    }
    $file = Join-Path $OutDir "$v-$name.json"
    # Cleanup runs before and after: keep both reports.
    if (Test-Path $file) { $file = Join-Path $OutDir "$v-$name-again.json" }
    $result | ConvertTo-Json -Depth 8 | Set-Content -Path $file -Encoding UTF8
    Write-Host "$v $name ok=$($result.ok) -> $file"
    return $result.ok
}

$failed = @()
if ($Phase -eq 'All') {
    if (-not (Invoke-Phase 'TrustCert' 'A')) { $failed += 'TrustCert' }
    foreach ($v in 'A', 'B') {
        foreach ($name in 'Cleanup', 'Prepare', 'Install', 'Check', 'Uninstall', 'Cleanup') {
            if (-not (Invoke-Phase $name $v)) { $failed += "$v $name" }
        }
    }
    if (-not (Invoke-Phase 'UntrustCert' 'A')) { $failed += 'UntrustCert' }
}
elseif (-not (Invoke-Phase $Phase $Variant)) {
    $failed += "$Variant $Phase"
}

if ($failed.Count -gt 0) {
    Write-Host "Failed phases: $($failed -join '; ')"
    exit 1
}
exit 0
