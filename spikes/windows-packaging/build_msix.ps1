# POC-7: wrap the PyInstaller bundle into two test-signed MSIX packages (CI only).
# Windows PowerShell 5.1. Keep this file ASCII.
#
#   build_msix.ps1 -BundleZip <zip> -ProbeDir <dir> -OutDir <dir> -WorkDir <dir>
param(
    [Parameter(Mandatory = $true)][string]$BundleZip,
    [Parameter(Mandatory = $true)][string]$ProbeDir,
    [Parameter(Mandatory = $true)][string]$OutDir,
    [Parameter(Mandatory = $true)][string]$WorkDir
)

$ErrorActionPreference = 'Stop'
$publisher = 'CN=Telcontar POC Test'

function Find-SdkTool([string]$name) {
    $root = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
    $found = Get-ChildItem -Path $root -Directory -Filter '10.*' |
        Sort-Object { [version]$_.Name } -Descending |
        ForEach-Object { Join-Path $_.FullName "x64\$name" } |
        Where-Object { Test-Path $_ } |
        Select-Object -First 1
    if (-not $found) { throw "$name not found under $root" }
    return $found
}

function Write-Utf8([string]$path, [string]$text) {
    [System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
}

$makeappx = Find-SdkTool 'makeappx.exe'
$signtool = Find-SdkTool 'signtool.exe'

New-Item -ItemType Directory -Force -Path $OutDir, $WorkDir | Out-Null
$OutDir = (Resolve-Path $OutDir).Path
$WorkDir = (Resolve-Path $WorkDir).Path

# Layout: telcontar\ (zip top folder stripped), probe\, assets\.
$extract = Join-Path $WorkDir 'extract'
$layout = Join-Path $WorkDir 'layout'
Expand-Archive -Path $BundleZip -DestinationPath $extract
$top = @(Get-ChildItem -Path $extract -Directory)
if ($top.Count -ne 1) { throw "expected one top folder in the zip, found $($top.Count)" }
New-Item -ItemType Directory -Force -Path $layout | Out-Null
Move-Item -Path $top[0].FullName -Destination (Join-Path $layout 'telcontar')
Copy-Item -Recurse -Path $ProbeDir -Destination (Join-Path $layout 'probe')
Copy-Item -Recurse -Path (Join-Path $PSScriptRoot 'assets') -Destination (Join-Path $layout 'assets')
foreach ($exe in 'telcontar\telcontar.exe', 'telcontar\telcontar-cli.exe', 'probe\verb_probe.exe') {
    if (-not (Test-Path (Join-Path $layout $exe))) { throw "missing in layout: $exe" }
}

# MSIX versions are four integers: 2.0.0.dev0 becomes 2.0.0.0.
$zipName = Split-Path $BundleZip -Leaf
if ($zipName -notmatch '^telcontar-(\d+)\.(\d+)\.(\d+)') { throw "no version in $zipName" }
$version = "$($Matches[1]).$($Matches[2]).$($Matches[3]).0"

# Throwaway code-signing certificate. Only the public .cer leaves the runner.
$cert = New-SelfSignedCertificate -Type Custom -KeyUsage DigitalSignature `
    -Subject $publisher -FriendlyName 'Telcontar POC-7 test' `
    -CertStoreLocation 'Cert:\CurrentUser\My' -NotAfter (Get-Date).AddDays(60) `
    -TextExtension @('2.5.29.37={text}1.3.6.1.5.5.7.3.3', '2.5.29.19={text}')

$packages = @()
try {
    Export-Certificate -Cert $cert -FilePath (Join-Path $OutDir 'telcontar-poc-test.cer') | Out-Null
    $template = Get-Content -Raw -Path (Join-Path $PSScriptRoot 'AppxManifest.template.xml')
    foreach ($variant in 'A', 'B') {
        $manifest = $template
        if ($variant -eq 'A') {
            $manifest = [regex]::Replace(
                $manifest, '(?s)[ \t]*<!-- VARIANT-B-BEGIN -->.*?<!-- VARIANT-B-END -->\r?\n', '')
        }
        $manifest = $manifest.Replace('@@VARIANT@@', $variant).Replace('@@VERSION@@', $version)
        $manifest = $manifest.Replace('@@PUBLISHER@@', $publisher)
        Write-Utf8 (Join-Path $layout 'AppxManifest.xml') $manifest
        Write-Utf8 (Join-Path $OutDir "AppxManifest.$variant.xml") $manifest

        $msix = Join-Path $OutDir "telcontar-poc-$variant.msix"
        # makeappx prints one line per file; keep the log in a file.
        $log = Join-Path $OutDir "makeappx-$variant.log"
        & $makeappx pack /o /h SHA256 /d $layout /p $msix > $log
        if ($LASTEXITCODE -ne 0) {
            Get-Content $log -Tail 40
            throw "makeappx failed for variant $variant ($LASTEXITCODE)"
        }
        & $signtool sign /fd SHA256 /sha1 $cert.Thumbprint /s My $msix
        if ($LASTEXITCODE -ne 0) { throw "signtool failed for variant $variant ($LASTEXITCODE)" }

        $signature = Get-AuthenticodeSignature -FilePath $msix
        $packages += [ordered]@{
            variant        = $variant
            file           = (Split-Path $msix -Leaf)
            bytes          = (Get-Item $msix).Length
            sha256         = (Get-FileHash $msix -Algorithm SHA256).Hash.ToLower()
            # signtool's exit code is the gate; these two are only a record.
            signer_subject   = [string]$signature.SignerCertificate.Subject
            signature_status = [string]$signature.Status
        }
    }
}
finally {
    Remove-Item -Path "Cert:\CurrentUser\My\$($cert.Thumbprint)" -DeleteKey
}

$info = [ordered]@{
    bundle_zip   = $zipName
    msix_version = $version
    publisher    = $publisher
    makeappx     = $makeappx
    signtool     = $signtool
    layout_bytes = (Get-ChildItem -Recurse -File $layout | Measure-Object -Sum Length).Sum
    layout_files = @(Get-ChildItem -Recurse -File $layout).Count
    packages     = $packages
}
Write-Utf8 (Join-Path $OutDir 'build-info.json') (($info | ConvertTo-Json -Depth 5) + "`n")
Copy-Item -Path (Join-Path $PSScriptRoot 'install_check.ps1') -Destination $OutDir
Get-Content (Join-Path $OutDir 'build-info.json')
