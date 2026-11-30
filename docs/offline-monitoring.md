# RC14: scheduled-monitoring interface (offline synthetic only)

The accepted V13 current-user synthetic runtime now has a fixed-interval
monitoring interface. This is not a scheduler, service, authenticated heartbeat,
spend monitor, alert channel, or live Google integration. Nothing is installed
or scheduled by these commands. No runtime permissions or stop gates change.

## Preparation and invocation

Use an owner-approved local code checkout and the exact example config in the
existing current-user synthetic profile. Create a new empty `monitoring`
subdirectory next to `clients.json` outside Git, inheriting the audited private
profile ACL; POSIX owner-only permissions are required. Do not reuse a directory
containing operational or unrelated files. Generate a new nonsecret 32-character
lowercase hex monitor ID (for example `[guid]::NewGuid().ToString('N')` in
PowerShell) and keep the same ID for this profile and the separate observer.
Do not reuse it across profiles. The commands do not create the directory.

    python -m marketing_engine monitor-sample --config <private-clients.json> --monitor-id <id>
    python -m marketing_engine monitor-status --config <private-clients.json> --monitor-id <id>

A separately authorized scheduler can invoke `monitor-sample` once per fixed
15-minute UTC slot. The command creates exactly one local JSON receipt per
slot with the observed watchdog status, issue codes, start/end timestamps and
monitor binding; the existing exclusive publish/readback mechanism is reused.
No overwrites, retries, cleanup, or export to Git/Drive. A duplicate sample
blocks; reconcile it rather than replacing the receipt. Clock reversal or
crossing a slot boundary blocks an incomplete observation. No raw provider
responses, customer IDs, credentials or filesystem paths are emitted.

An independently operated observer can invoke `monitor-status` after each
quarter-hour boundary. It checks the immediately preceding completed slot and
any existing current-slot receipt and rechecks the current watchdog. A missing
preceding slot, attention receipt or current drift results in exit 2; malformed,
oversize, unsafe or misbound files also block. Exit 0 indicates no discrepancy
in the checked observations only. At first startup a preceding slot is
normally missing: do not create historical receipts to obtain a pass. The
observer checks only these two slots, not all historical coverage. UTC avoids
local timezone/DST shifts, not host clock tampering. The monitor ID is not a
signature. An independent authenticated external observer is still needed to
detect a dead host, scheduler failure, replay/tampering and deliver alerts.

No retention job is installed. At most 96 receipts/day under ordinary clock
progression, each limited to 4096 bytes. Owner-approved archival/retention and
capacity monitoring are required before continuous use. Never delete records
solely to suppress a warning. Separate installation, heartbeat and actual
alert-delivery tests remain NOT_RUN. No Google API calls, monitoring of spend,
or automatic campaign pauses. Production remains BLOCKED.

The RC15 Windows integration generates a bounded seven-day local pilot with two
Task Scheduler definitions: [Windows monitoring pilot](windows-monitoring-pilot.md).
Generation and native syntax validation do not register or run tasks.
