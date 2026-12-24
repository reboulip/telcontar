# Check the per-user MSI on a Windows runner: install, verify, connect integrations, upgrade,
# uninstall.
#   msi_check.ps1 -Msi <release msi> -MsiNext <same bundle, higher version> -OutDir <evidence>
# Run from the repository root, in the project env (the smoke test needs it). Writes
# msi-check.json and the msiexec logs in -OutDir and exits 1 when a check fails.
# The integrations (Claude Code entry and skills, the right-click menu) go to the real user
# profile and HKCU of the runner, in the default data folder: the MSI's own uninstall action runs
# without TCT_HOME, so this check does too.
# To extend: add a check to $checks in the phase it belongs to (install, upgrade or uninstall).
param(
    [Parameter(Mandatory)][string]$Msi,
    [Parameter(Mandatory)][string]$MsiNext,
    [Parameter(Mandatory)][string]$OutDir
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $OutDir | Out-Null
$Msi = (Resolve-Path $Msi).Path
$MsiNext = (Resolve-Path $MsiNext).Path

$target = Join-Path $env:LOCALAPPDATA 'Programs\Telcontar'
$shortcut = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Telcontar.lnk'
$claudeConfig = Join-Path $env:USERPROFILE '.claude.json'
$menuKeys = @('HKCU:\Software\Classes\Directory\shell\Telcontar',
    'HKCU:\Software\Classes\Directory\Background\shell\Telcontar')
$checks = [ordered]@{}
$facts = [ordered]@{}

function Invoke-Msi([string]$Verb, [string]$Package, [string]$Name, [string]$More = '') {
    $log = Join-Path $OutDir "$Name.log"
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $p = Start-Process msiexec.exe -Wait -PassThru -ArgumentList `
        "$Verb `"$Package`" /qn /norestart /l*v `"$log`" $More"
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

# The SHA-256 of a file, or 'absent': "byte-identical" also covers a file tct created, then removed.
function Get-FileState([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return 'absent' }
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
}

function Test-ClaudeEntry {
    (Test-Path -LiteralPath $claudeConfig) -and
        ((Get-Content -Raw -LiteralPath $claudeConfig) -match '"telcontar"')
}

function Get-MenuCount { @($menuKeys | Where-Object { Test-Path $_ }).Count }

# Defender's service restarts at times when its settings change (0x800106ba): try again for a minute.
function Invoke-Defender([scriptblock]$Action) {
    for ($try = 1; ; $try++) {
        try { return & $Action }
        catch { if ($try -ge 12) { throw }; Start-Sleep -Seconds 5 }
    }
}

try {
    # Bit 8 of the summary "Word Count" property: the package needs no elevation.
    # The installer COM object only supports late binding.
    function Invoke-Com($object, [string]$member, [string]$kind, [object[]]$arguments) {
        $object.GetType().InvokeMember($member, $kind, $null, $object, $arguments)
    }
    $installer = New-Object -ComObject WindowsInstaller.Installer
    $db = Invoke-Com $installer 'OpenDatabase' 'InvokeMethod' @($Msi, 0)
    $summary = Invoke-Com $db 'SummaryInformation' 'GetProperty' @(0)
    $wordCount = Invoke-Com $summary 'Property' 'GetProperty' @(15)
    $facts.platform = Invoke-Com $summary 'Property' 'GetProperty' @(7)  # Template: "x64;1033"
    $checks.package_declares_no_elevation = [bool]($wordCount -band 8)
    foreach ($o in $summary, $db) { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($o) }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()

    $facts.msi_mb = [math]::Round((Get-Item $Msi).Length / 1MB, 1)

    # --- install ---
    Invoke-Msi '/i' $Msi 'install'
    $files = Get-ChildItem $target -Recurse -File
    $facts.installed_files = $files.Count
    $facts.installed_mb = [math]::Round(($files | Measure-Object Length -Sum).Sum / 1MB, 1)
    $facts.longest_path = ($files | ForEach-Object { $_.FullName.Length } | Measure-Object -Maximum).Maximum
    $checks.tct_exe_under_user_profile = Test-Path (Join-Path $target 'tct.exe')
    $checks.user_path_updated = Test-UserPath
    $checks.start_menu_shortcut = Test-Path $shortcut
    if ($checks.start_menu_shortcut) {
        $link = (New-Object -ComObject WScript.Shell).CreateShortcut($shortcut)
        $facts.shortcut = "$($link.TargetPath) $($link.Arguments)"
        $checks.shortcut_runs_tct_app = ($link.TargetPath -like '*\Programs\Telcontar\tct.exe') -and
            ($link.Arguments -eq 'app')
    }
    $checks.one_uninstall_entry = @(Get-Entry).Count -eq 1
    # A fact, not a check: an elevated runner may register a per-user package under HKLM (the first
    # dry run did); only a standard user's install proves the HKCU entry, and that is a Gate G5 test.
    $facts.entry_key = (@(Get-Entry) | ForEach-Object { $_.PSPath -replace '^.*Registry::', '' }) -join '; '

    # Resolve "tct" through the PATH a new terminal would get, then restore the session's own.
    $sessionPath = $env:Path
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
        [Environment]::GetEnvironmentVariable('Path', 'User')
    $found = (Get-Command tct -ErrorAction SilentlyContinue).Source
    $version = (& tct --version) -join ' '
    $env:Path = $sessionPath
    $facts.tct_on_path = $found
    $facts.tct_version_output = $version
    $checks.tct_runs_from_path = ($found -like '*\Programs\Telcontar\tct.exe') -and ($version -like 'tct *')

    # The smoke test of the installed program: init, scan, graph, MCP handshake, setup, skills.
    & uv run --no-sync python packaging/windows/smoke_test.py $target 2>&1 |
        Tee-Object (Join-Path $OutDir 'smoke-installed.log')
    $checks.smoke_test_of_install = $LASTEXITCODE -eq 0
    # "tct daemon --stop" does not wait for the daemon to exit: the upgrade must not find tct.exe in use.
    $deadline = (Get-Date).AddSeconds(60)
    while ((Get-Process tct -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$target\*" }) -and
        (Get-Date) -lt $deadline) { Start-Sleep -Seconds 1 }

    # --- integrations (AM7): what the package's removal must take back with "tct uninstall --all" ---
    $facts.claude_config_before = Get-FileState $claudeConfig
    $facts.menu_keys_before = Get-MenuCount
    Remove-Item Env:TCT_HOME, Env:TCT_REGISTRY_ROOT -ErrorAction SilentlyContinue
    $tct = Join-Path $target 'tct.exe'
    & $tct install claude-code explorer --command $tct 2>&1 |
        Tee-Object (Join-Path $OutDir 'install-integrations.log')
    $checks.integrations_installed = ($LASTEXITCODE -eq 0) -and (Test-ClaudeEntry) -and
        ((Get-MenuCount) -eq 2)

    # --- a base in Documents, which Defender's controlled folder access guards (issue #84) ---
    # A runner excludes C:\ from Defender, which also turns this protection off, and that is how 2.0.0
    # shipped without anyone seeing it: take the exclusions out for this check, and put them back after.
    $before = Invoke-Defender { Get-MpPreference }
    $base = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'tct-protected'
    New-Item -ItemType Directory -Force $base | Out-Null
    try {
        Invoke-Defender {
            foreach ($path in $before.ExclusionPath) { Remove-MpPreference -ExclusionPath $path }
            Set-MpPreference -DisableRealtimeMonitoring $false -MAPSReporting Advanced `
                -EnableControlledFolderAccess Enabled
        }
        Start-Sleep -Seconds 20
        $facts.defender = Invoke-Defender { Get-MpComputerStatus } |
            Select-Object AMRunningMode, RealTimeProtectionEnabled, IsTamperProtected
        $facts.protected_init = (& $tct init $base --json 2>&1) -join ' '
        $checks.protected_folder_is_named = $facts.protected_init -match 'write_refused'
        # The runner is elevated: Windows does not ask. The question itself is for a person to try.
        $facts.allow_folders = (& $tct allow-folders 2>&1) -join ' '
        $checks.program_is_allowed = (Invoke-Defender { Get-MpPreference }).ControlledFolderAccessAllowedApplications -contains $tct
        Start-Sleep -Seconds 10
        $facts.allowed_init = (& $tct init $base --json 2>&1) -join ' '
        $checks.allowed_program_makes_the_base = Test-Path (Join-Path $base '.tct\kb.toml')
    }
    finally {
        Invoke-Defender {
            Set-MpPreference -EnableControlledFolderAccess Disabled `
                -DisableRealtimeMonitoring $before.DisableRealtimeMonitoring `
                -MAPSReporting $before.MAPSReporting
            Remove-MpPreference -ControlledFolderAccessAllowedApplications $tct
            foreach ($path in $before.ExclusionPath) { Add-MpPreference -ExclusionPath $path }
        }
        & $tct daemon --stop | Out-Null
    }

    # --- upgrade, as "tct update" runs it, while an AI app keeps a "tct mcp" open ---
    $start = [Diagnostics.ProcessStartInfo]::new($tct, 'mcp')
    $start.UseShellExecute = $false
    $start.RedirectStandardInput = $true  # held open: the server stays until it is ended
    $start.RedirectStandardOutput = $true
    $mcp = [Diagnostics.Process]::Start($start)
    Start-Sleep -Seconds 5
    $checks.mcp_server_runs_before_upgrade = -not $mcp.HasExited
    # 3010 (files in use, restart needed) fails here.
    Invoke-Msi '/i' $MsiNext 'upgrade' 'RELAUNCH=1'
    $checks.upgrade_ends_the_mcp_server = $mcp.WaitForExit(5000)
    # RELAUNCH opens the app, which starts the daemon of the new version.
    $deadline = (Get-Date).AddSeconds(90)
    do {
        Start-Sleep -Seconds 2
        $status = (& $tct daemon --status --json) -join "`n" | ConvertFrom-Json
    } while (-not $status.running -and (Get-Date) -lt $deadline)
    $checks.upgrade_opens_the_app_again = [bool]$status.running
    $entries = @(Get-Entry)
    $facts.version_after_upgrade = ($entries | ForEach-Object DisplayVersion) -join ','
    $checks.upgrade_keeps_one_entry = $entries.Count -eq 1
    $checks.upgrade_keeps_program = Test-Path (Join-Path $target 'tct.exe')
    $checks.upgrade_keeps_path_once = @([Environment]::GetEnvironmentVariable('Path', 'User') -split ';' |
        Where-Object { $_.TrimEnd('\') -ieq $target }).Count -eq 1
    $checks.upgrade_keeps_integrations = (Test-ClaudeEntry) -and ((Get-MenuCount) -eq 2)

    # --- uninstall ---
    Invoke-Msi '/x' $MsiNext 'uninstall'
    $left = @()
    if (Test-Path $target) { $left = @(Get-ChildItem $target -Recurse -Force) }
    $facts.leftover_items = $left.Count
    $facts.leftover_folder = Test-Path $target
    $checks.uninstall_removes_files = $left.Count -eq 0
    $checks.uninstall_cleans_path = -not (Test-UserPath)
    $checks.uninstall_removes_shortcut = -not (Test-Path $shortcut)
    $checks.uninstall_removes_entry = @(Get-Entry).Count -eq 0
    $checks.uninstall_removes_setup_key = -not (Test-Path 'HKCU:\Software\Telcontar\Setup')
    # Evidence of the uninstall action's run: its install record ({} once everything was taken out).
    $manifest = Join-Path $env:LOCALAPPDATA 'telcontar\install\manifest.json'
    if (Test-Path $manifest) { $facts.install_record_after = Get-Content -Raw $manifest }
    $facts.claude_config_after = Get-FileState $claudeConfig
    $checks.uninstall_restores_claude_config = $facts.claude_config_after -eq $facts.claude_config_before
    $checks.uninstall_removes_explorer_menu = (Get-MenuCount) -eq 0
}
catch {
    $facts.error = "$_"
}

$ok = (-not $facts.Contains('error')) -and -not ($checks.Values -contains $false)
$result = [ordered]@{ ok = $ok; checks = $checks; facts = $facts }
$result | ConvertTo-Json -Depth 4 | Tee-Object (Join-Path $OutDir 'msi-check.json')
if (-not $ok) { exit 1 }
