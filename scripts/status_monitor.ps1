$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$pidFile = Join-Path $repoRoot "run\monitor.pid"
$outLog = Join-Path $repoRoot "logs\monitor.out.log"
$errLog = Join-Path $repoRoot "logs\monitor.err.log"

if (-not (Test-Path $pidFile)) {
  Write-Output "status: stopped (no pid file)"
} else {
  try {
    $monitorPid = [int](Get-Content $pidFile -ErrorAction Stop)
    $proc = Get-Process -Id $monitorPid -ErrorAction SilentlyContinue
    if ($proc) {
      Write-Output "status: running"
      Write-Output "pid: $monitorPid"
      Write-Output "start: $($proc.StartTime)"
      Write-Output "name: $($proc.ProcessName)"
    } else {
      Write-Output "status: stopped (stale pid file)"
      Write-Output "stale pid: $monitorPid"
      Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
      Write-Output "action: stale pid file removed"
    }
  } catch {
    Write-Output "status: stopped (invalid pid file)"
  }
}

if (Test-Path $outLog) {
  Write-Output "--- monitor.out (last 20) ---"
  Get-Content $outLog -Tail 20
}

if (Test-Path $errLog) {
  Write-Output "--- monitor.err (last 20) ---"
  Get-Content $errLog -Tail 20
}

