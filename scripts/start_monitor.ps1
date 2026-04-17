param(
  [string]$ConfigPath = "config/monitors.yaml",
  [switch]$DryRun,
  [switch]$NotifyInitial,
  [switch]$ManualVerify,
  [switch]$Once
)

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$runDir = Join-Path $repoRoot "run"
$logDir = Join-Path $repoRoot "logs"
$pidFile = Join-Path $runDir "monitor.pid"
$outLog = Join-Path $logDir "monitor.out.log"
$errLog = Join-Path $logDir "monitor.err.log"

New-Item -ItemType Directory -Path $runDir -Force | Out-Null
New-Item -ItemType Directory -Path $logDir -Force | Out-Null

if (Test-Path $pidFile) {
  try {
    $existingPid = [int](Get-Content $pidFile -ErrorAction Stop)
    $existingProc = Get-Process -Id $existingPid -ErrorAction SilentlyContinue
    if ($existingProc) {
      Write-Output "already running: pid=$existingPid"
      exit 1
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
  } catch {
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
  }
}

$args = @("main.py", "--config", $ConfigPath)
if ($DryRun) { $args += "--dry-run" }
if ($NotifyInitial) { $args += "--notify-initial" }
if ($ManualVerify) { $args += "--manual-verify" }
if ($Once) { $args += "--once" }

$p = Start-Process -FilePath python -ArgumentList $args -WorkingDirectory $repoRoot -RedirectStandardOutput $outLog -RedirectStandardError $errLog -PassThru
$p.Id | Set-Content $pidFile -Encoding ASCII

Write-Output "started: pid=$($p.Id)"
Write-Output "stdout: $outLog"
Write-Output "stderr: $errLog"
