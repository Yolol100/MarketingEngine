# Local scheduler calculation and queue fixture

n8n is the sole timer for the staging runtime: one 15-minute Schedule Trigger calls the internal worker API. The Engine's `due()` function is the sole calendar planner and uses Europe/Amsterdam for daily 07.00, weekly Monday 08.00 and monthly day 1 at 09.00. There is no background loop in this module.

The CLI is one-shot only. Use a temporary SQLite path for offline QA. Post-change accepts the same UUID on repeated notifications and remains deduplicated. The worker claims before its callback; an unknown outcome is never replayed automatically. An interrupted running job requires reconciliation. A callback must return exact True only after evidence is durable. The production/staging PostgreSQL queue is separate and is called by the internal worker API. No provider credentials or live campaign writes are available.
