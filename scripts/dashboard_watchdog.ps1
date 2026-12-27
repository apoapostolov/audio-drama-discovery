$port = 10000
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$vbs = Join-Path $here 'dashboard_service.vbs'
$log = Join-Path $env:LOCALAPPDATA 'drama-discovery-dashboard.log'

$listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
if (-not $listener) {
    Start-Process -FilePath "$env:WINDIR\System32\wscript.exe" -ArgumentList "`"$vbs`"" -WindowStyle Hidden
    Add-Content -Path $log -Value "$(Get-Date -Format o) watchdog restarted dashboard"
}
