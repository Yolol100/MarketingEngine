# RC15: bounded Windows Task Scheduler pilot (synthetic only)

Use the offline acceptance workflow from RC13. This pilot prepares two task
XML definitions for the existing synthetic current-user profile. It does not
register, enable, start, delete or modify any Windows task itself. It cannot
access Google or establish an independent heartbeat or alert channel.

## Requirements and local plan

Use a fresh reviewed checkout in a stable, user-controlled local directory,
not a temporary checkout. Pin the exact commit, use CPython 3.11 x64 and the
project-local `.venv`, and complete current-profile acceptance. Keep Git and
Windows PowerShell available on a trusted PATH. No secrets or operational
configuration in the checkout. The existing private profile and its stop
marker must pass the read-only profile audit. Prepare a new empty monitoring
subdirectory as described in [offline-monitoring.md](offline-monitoring.md),
inheriting the audited profile ACL. Do not overwrite existing files or reuse
old monitoring receipts. A profile shared with another runtime is out of scope.

In a non-elevated PowerShell at the reviewed checkout, keep this plan local:

    $commit = (git rev-parse HEAD).Trim()
    # Compare $commit to the explicitly selected main commit before proceeding.
    $monitor = [guid]::NewGuid().ToString('N')
    $raw = & .\.venv\Scripts\python.exe -m scripts.windows_monitor_task plan --expected-commit $commit --monitor-id $monitor
    if ($LASTEXITCODE -ne 0) { throw 'LOCAL_PILOT_PLAN_BLOCKED' }
    $plan = $raw | ConvertFrom-Json
    $plan | Select-Object status,first_slot_utc,end_utc,scheduler,production

Do not send the XML to chat or Git; it contains a local user SID and paths.
Both tasks use a fixed direct Python action (no shell), the exact commit and
current Windows user, interactive-token/least-privilege execution and a 3-minute
limit. They start at minute 2 (sampler) and minute 7 (observer) of each UTC
quarter, starting two quarters from planning time, with a shared seven-day
end boundary. No missed-run catch-up, automatic retry, wake, elevated account,
password or on-demand launch. They do not run when the user is logged out or
the computer is asleep. Windows may delay or miss triggers; the runner refuses
late starts and rechecks identity, code, profile and slot. A missing stop marker
or invalid profile blocks the task rather than writing a healthy receipt.

## Native validation, then optional owner registration

Microsoft documents `TASK_VALIDATE_ONLY=1` and `TASK_CREATE=2` as separate
operations. Validate both definitions first; this does not create tasks:

    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $svc = New-Object -ComObject Schedule.Service
    $svc.Connect()
    $folder = $svc.GetFolder('\')
    foreach ($t in $plan.tasks) {
        $null = $folder.RegisterTask($t.task_name, $t.xml, 1, $sid, $null, 3, $null)
    }

Only after reviewing the exact two definitions and explicitly deciding to
start the seven-day pilot, the owner may use the following create-only calls.
Do not use update/create-or-update/Force or run elevated. Check that neither
exact task name exists first and the plan's first slot is still in the future.
If either create fails, stop and review any task already created; do not retry
or silently overwrite. The owner can remove only the verified new task(s).

    foreach ($t in $plan.tasks) {
        $null = $folder.RegisterTask($t.task_name, $t.xml, 2, $sid, $null, 3, $null)
    }

Read back both definitions and inspect the principal, action, triggers and
settings in Task Scheduler. Record task names and exact commit privately.
After scheduled execution, check the matching tasks' last result:

    foreach ($t in $plan.tasks) {
        Get-ScheduledTaskInfo -TaskName $t.task_name -TaskPath '\' |
            Select-Object LastRunTime,LastTaskResult,NextRunTime,NumberOfMissedRuns
    }

Exit 0 means the task's bounded local observation had no discrepancy; exit 2
means attention or a blocked preflight. The first observer may report a missing
preceding slot; do not fabricate historical receipts. A task result alone
cannot establish scheduler reliability. Verify the actual local create-only
receipts and observer results across successive slots, including a deliberate
synthetic missing-slot scenario in a separate test profile. No independent
observer, off-host alert delivery or real budget watchdog is installed.

## Stop and rollback

The pilot ends automatically at its time boundary, but the task definitions
remain visible. To stop early, inspect and disable only the exact two newly
created task names using Task Scheduler, then remove those verified tasks if
wanted. Never remove other tasks, the stop flag, the profile, or monitoring
receipts. Before changing the checkout or replacing it with a newer main
version, disable the pilot. Same-user processes can modify the checkout/state;
this is not a protected operational service. A dead host cannot alert itself.
Production remains BLOCKED.

Official references: Microsoft [Task Scheduler schema](https://learn.microsoft.com/en-us/windows/win32/taskschd/task-scheduler-schema),
[RegisterTask](https://learn.microsoft.com/en-us/windows/win32/taskschd/taskfolder-registertask),
[UTC StartBoundary](https://learn.microsoft.com/en-us/windows/win32/api/taskschd/nf-taskschd-itrigger-get_startboundary),
[interactive token](https://learn.microsoft.com/en-us/windows/win32/taskschd/principal-logontype).
