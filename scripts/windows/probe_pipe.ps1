# Maintainer check: can another OS user open the daemon pipe? See ROADMAP gate G2 and the G2 test book.
# Expected as the owner: CONNECTED (exit 1). Expected as another (non-admin) user: REFUSED ... UnauthorizedAccessException (exit 0).
# Any other failure (pipe not found, timeout) says NOT REACHED and exits 2: it proves nothing about the DACL.
param([Parameter(Mandatory = $true)][string]$PipeName)

# Accept \\.\pipe\telcontar-..., the bare name, or the same text with quotes or doubled backslashes (a JSON copy).
if ($PipeName -match 'telcontar-[0-9a-f]+-[0-9a-f]+') { $name = $Matches[0] } else {
    Write-Output "NOT REACHED: '$PipeName' holds no telcontar pipe name"
    exit 2
}
$pipe = New-Object System.IO.Pipes.NamedPipeClientStream('.', $name, 'InOut')
try {
    $pipe.Connect(3000)
    Write-Output "CONNECTED as $env:USERNAME to $name"
    exit 1
} catch {
    $inner = $_.Exception
    if ($inner.InnerException) { $inner = $inner.InnerException }
    $kind = $inner.GetType().Name
    if ($kind -eq 'UnauthorizedAccessException') {
        Write-Output "REFUSED for $env:USERNAME on ${name}: ${kind}: $($inner.Message)"
        exit 0
    }
    Write-Output "NOT REACHED for $env:USERNAME on ${name}: ${kind}: $($inner.Message)"
    exit 2
} finally {
    $pipe.Dispose()
}
