$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$pidFile = Join-Path $repoRoot "run\monitor.pid"

if (-not (Test-Path $pidFile)) {
  Write-Output "not running (no pid file)"
  exit 0
}

try {
  $monitorPid = [int](Get-Content $pidFile -ErrorAction Stop)
} catch {
  Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
  Write-Output "invalid pid file removed"
  exit 0
}

$proc = Get-Process -Id $monitorPid -ErrorAction SilentlyContinue
if ($proc) {
  Stop-Process -Id $monitorPid -Force
  Write-Output "stopped: pid=$monitorPid"
} else {
  Write-Output "process not found (stale pid): $monitorPid"
}

Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
