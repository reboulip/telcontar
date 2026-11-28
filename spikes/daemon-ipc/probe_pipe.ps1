# Maintainer check: can another OS user open the daemon pipe? See README.md.
# Expected as the owner: CONNECTED. Expected as another (non-admin) user: REFUSED.
param([Parameter(Mandatory = $true)][string]$PipeName)

$name = $PipeName -replace '^\\\\\.\\pipe\\', ''
$pipe = New-Object System.IO.Pipes.NamedPipeClientStream('.', $name, 'InOut')
try {
    $pipe.Connect(3000)
    Write-Output "CONNECTED as $env:USERNAME to $name"
    exit 1
} catch {
    $inner = $_.Exception
    if ($inner.InnerException) { $inner = $inner.InnerException }
    Write-Output "REFUSED for $env:USERNAME on ${name}: $($inner.GetType().Name): $($inner.Message)"
    exit 0
} finally {
    $pipe.Dispose()
}
