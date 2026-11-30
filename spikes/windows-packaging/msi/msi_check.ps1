# POC check of the per-user MSI: install, verify, upgrade, uninstall. Writes
# msi-check.json in -OutDir and exits 1 when a check fails. Spike code.
param(
    [Parameter(Mandatory)][string]$Msi,
    [Parameter(Mandatory)][string]$MsiNext,
    [Parameter(Mandatory)][string]$OutDir
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $OutDir | Out-Null

$target = Join-Path $env:LOCALAPPDATA 'Programs\Telcontar'
$shortcut = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Telcontar.lnk'
$checks = [ordered]@{}
$facts = [ordered]@{}

function Invoke-Msi([string]$Verb, [string]$Package, [string]$Name) {
    $log = Join-Path $OutDir "$Name.log"
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $p = Start-Process msiexec.exe -Wait -PassThru -ArgumentList `
        "$Verb `"$Package`" /qn /norestart /l*v `"$log`""
    $facts["$($Name)_seconds"] = [math]::Round($watch.Elapsed.TotalSeconds, 1)
    $facts["$($Name)_exit"] = $p.ExitCode
    if ($p.ExitCode -ne 0) { throw "msiexec $Verb exited $($p.ExitCode), see $log" }
}

function Get-Entry {
    foreach ($hive in 'HKCU:', 'HKLM:') {
        Get-ItemProperty "$hive\Software\Microsoft\Windows\CurrentVersion\Uninstall\*" `
            -ErrorAction SilentlyContinue |
            Where-Object { $_.PSObject.Properties['DisplayName'] -and $_.DisplayName -eq 'Telcontar' }
    }
}

function Test-UserPath {
    $value = [Environment]::GetEnvironmentVariable('Path', 'User')
    [bool](($value -split ';') | Where-Object { $_.TrimEnd('\') -ieq $target })
}

try {
    # Bit 8 of the summary "Word Count" property: the package needs no elevation.
    # The installer COM object only supports late binding.
    function Invoke-Com($object, [string]$member, [string]$kind, [object[]]$arguments) {
        $object.GetType().InvokeMember($member, $kind, $null, $object, $arguments)
    }
    $installer = New-Object -ComObject WindowsInstaller.Installer
    $db = Invoke-Com $installer 'OpenDatabase' 'InvokeMethod' @((Resolve-Path $Msi).Path, 0)
    $summary = Invoke-Com $db 'SummaryInformation' 'GetProperty' @(0)
    $wordCount = Invoke-Com $summary 'Property' 'GetProperty' @(15)
    $checks.package_declares_no_elevation = [bool]($wordCount -band 8)
    foreach ($o in $summary, $db) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($o) }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()

    $facts.msi_mb = [math]::Round((Get-Item $Msi).Length / 1MB, 1)

    Invoke-Msi '/i' $Msi 'install'
    $files = Get-ChildItem $target -Recurse -File
    $facts.installed_files = $files.Count
    $facts.installed_mb = [math]::Round(($files | Measure-Object Length -Sum).Sum / 1MB, 1)
    $facts.longest_path = ($files | ForEach-Object { $_.FullName.Length } | Measure-Object -Maximum).Maximum
    $checks.installed_under_user_profile = Test-Path (Join-Path $target 'telcontar.exe')
    $checks.tct_exe_present = Test-Path (Join-Path $target 'tct.exe')
    $checks.user_path_updated = Test-UserPath
    $checks.start_menu_shortcut = Test-Path $shortcut
    $checks.one_uninstall_entry = @(Get-Entry).Count -eq 1

    # Resolve "tct" through the PATH a new terminal would get, then restore the session's own.
    $sessionPath = $env:Path
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
        [Environment]::GetEnvironmentVariable('Path', 'User')
    $version = (& tct --version) -join ' '
    $facts.tct_version_output = $version
    $checks.tct_runs_from_path = ($LASTEXITCODE -eq 0) -and ($version -like 'telcontar *')
    $env:Path = $sessionPath

    & uv run python packaging/windows/smoke_test.py $target 2>&1 |
        Tee-Object (Join-Path $OutDir 'smoke-installed.log')
    $checks.mcp_handshake_from_install = $LASTEXITCODE -eq 0

    Invoke-Msi '/i' $MsiNext 'upgrade'
    $entries = @(Get-Entry)
    $facts.version_after_upgrade = ($entries | ForEach-Object DisplayVersion) -join ','
    $checks.upgrade_keeps_one_entry = $entries.Count -eq 1
    $checks.upgrade_keeps_program = Test-Path (Join-Path $target 'tct.exe')
    $checks.upgrade_keeps_path_once = @([Environment]::GetEnvironmentVariable('Path', 'User') -split ';' |
        Where-Object { $_.TrimEnd('\') -ieq $target }).Count -eq 1

    Invoke-Msi '/x' $MsiNext 'uninstall'
    $left = @()
    if (Test-Path $target) { $left = @(Get-ChildItem $target -Recurse -Force) }
    $facts.leftover_items = $left.Count
    $facts.leftover_folder = Test-Path $target
    $checks.uninstall_removes_files = $left.Count -eq 0
    $checks.uninstall_cleans_path = -not (Test-UserPath)
    $checks.uninstall_removes_shortcut = -not (Test-Path $shortcut)
    $checks.uninstall_removes_entry = @(Get-Entry).Count -eq 0
}
catch {
    $facts.error = "$_"
}

$ok = (-not $facts.Contains('error')) -and -not ($checks.Values -contains $false)
$result = [ordered]@{ ok = $ok; checks = $checks; facts = $facts }
$result | ConvertTo-Json -Depth 4 | Tee-Object (Join-Path $OutDir 'msi-check.json')
if (-not $ok) { exit 1 }
