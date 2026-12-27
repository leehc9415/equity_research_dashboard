# Daily backfill of past insider filings (scheduled task insider_backfill, 00:45, after the OpenDART daily quota resets).
# Newest day first; resumes where the last run stopped; disables its own task once nothing is left to fetch.
# ASCII only: Windows PowerShell 5.1 misreads UTF-8 without BOM.
param([string]$From = '20200101', [string]$To = '20260806',
      [string]$DataRoot = "$env:USERPROFILE\Documents\stockDB\data\insider", [string]$TaskName = 'insider_backfill')
$py = "$env:USERPROFILE\Documents\stockDB\.venv\Scripts\python.exe"
$log = Join-Path $DataRoot 'backfill.log'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUNBUFFERED = '1'
Set-Location $PSScriptRoot
Add-Content $log "===== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" -Encoding UTF8
cmd /c "`"$py`" collect.py --from $From --to $To --data-root `"$DataRoot`" --no-feed --workers 6 --max-calls 16000 >> `"$log`" 2>&1"
$code = $LASTEXITCODE
# last line of a clean run is "API <calls> N<times>"; N = 0 means every day is already complete
if ($code -eq 0 -and (Get-Content $log -Tail 1 -Encoding UTF8) -match '^API \S+ 0\D*$') {
    Add-Content $log 'backfill complete: task disabled' -Encoding UTF8
    Disable-ScheduledTask -TaskName $TaskName | Out-Null
}
exit $code
