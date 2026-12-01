# Daily morning sweep: builds jobs/Job_Leads_<today>.xlsx (or appends to it if it already exists), then ranks it.
# Run by the Task Scheduler task "ResumeWorkstation Daily Sweep" (install: powershell -File run_daily.ps1 -Install).
# It only searches and writes the Excel/ranking. It never sends anything: applying still waits for the user's yes.
param([switch]$Install, [switch]$Uninstall, [string]$At = "07:30")
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Task = "ResumeWorkstation Daily Sweep"

if ($Uninstall) { Unregister-ScheduledTask -TaskName $Task -Confirm:$false; "removed $Task"; return }
if ($Install) {
    $a = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Root\run_daily.ps1`"" -WorkingDirectory $Root
    $t = New-ScheduledTaskTrigger -Daily -At $At
    # StartWhenAvailable: if the PC was off/asleep at $At, run as soon as it is back. 90 min hard limit.
    $s = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 90) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $Task -Action $a -Trigger $t -Settings $s -Force | Out-Null
    Get-ScheduledTask -TaskName $Task | Select-Object TaskName, State
    return
}

Set-Location $Root
$env:PYTHONIOENCODING = "utf-8"
$today = Get-Date -Format "yyyy-MM-dd"
New-Item -ItemType Directory -Force "$Root\jobs\logs" | Out-Null
$log = "$Root\jobs\logs\daily_$today.log"
$py = "$Root\.venv\Scripts\python.exe"
"=== daily sweep start $(Get-Date -Format s)" | Out-File $log -Append -Encoding utf8
$extra = @()
if (Test-Path "$Root\jobs\Job_Leads_$today.xlsx") { $extra = @("--append") }
& $py "$Root\scraper\find_jobs.py" @extra *>> $log
"=== find_jobs exit $LASTEXITCODE" | Out-File $log -Append -Encoding utf8
& $py "$Root\src\rank_leads.py" *>> $log
"=== rank_leads exit $LASTEXITCODE  end $(Get-Date -Format s)" | Out-File $log -Append -Encoding utf8
