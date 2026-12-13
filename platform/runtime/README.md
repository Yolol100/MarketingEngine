# Internal staging worker

This service is intentionally restricted to the synthetic `qa_tenant`. It exposes only GET `/health` and POST `/tick` on the internal Podman network. Do not publish a host port or attach a public reverse proxy. The n8n container is already attached to `webactueel-test-network`, which is marked internal.

The worker runs as UID 65532, with a read-only root filesystem, no Linux capabilities, no-new-privileges and fixed CPU/memory/PID limits. PostgreSQL 16 runs as UID 70 on the same internal network, without a published port, using a persistent Podman volume and SCRAM authentication. The worker connects as `me_worker`, then assumes the no-login `me_tenant_qa_tenant` role. That role can only read the synthetic tenant and operate its fixed task/report/audit tables. No Google credentials, API transport, campaigns, customer data, emails or budget changes are available to this service.

Create two Podman secrets named `me-pg-owner-password` and `me-pg-worker-password`. Use the owner secret as `POSTGRES_PASSWORD_FILE` and mount the worker secret at `/run/secrets/me-pg-worker-password` in both the database (during provisioning) and worker containers. Apply migrations 001-003, then `provision.sql` as the database owner. Do not pass secret values in commands, logs, workflow parameters or source files.

n8n is the sole timer. Its draft workflow has a 15-minute Schedule Trigger and a Manual Trigger; both call the fixed offline tick. The workflow remains unpublished until live provider grants and the full review are complete. Manual test executions write only synthetic offline report-plan counts and task receipts to this staging database. Repeated calls use unique tenant/task/slot keys and cannot replay a completed task.

The report counts (73, 35 Ads, 22 GA4, 14 GSC, 2 GTM) are offline request-plan coverage, not live provider performance metrics. Every response explicitly says `OFFLINE_ONLY` and `live_status=NOT_RUN`.

Build with the pinned Python base image and `requirements-runtime.txt`. Never add provider secrets to the image or source tree.

## Deployment and approval boundary

The default HTTP bind is loopback, with a mandatory independent 64-hex-character bearer secret from a private file (mount with UID 65532, mode 0400). A non-loopback bind requires a TLS certificate/key pair; use an approved private hostname and trusted internal CA. Configure the n8n credential through the authorized credential UI, not in workflow code. Never disable certificate verification, AppArmor, SSRF safeguards or use another project's database credentials. Do not publish a public port. The worker limits each tick to 32 claimed tasks and validates existing audit receipts before acknowledging duplicates.

Observed staging blockers: PostgreSQL process signaling was denied by the active AppArmor policy, preventing clean shutdown/restart; the shared n8n HTTP node rejected the temporary private IP under its SSRF policy. The temporary IP is no longer a target. The existing n8n draft has an explicit failing connection gate; keep it unpublished until an authorized administrator provisions the precise private route and a reviewed independent credential, confirms TLS and verifies clean persistent database restart. No blanket allowlists or security-policy edits are part of this candidate. An alternative native PostgreSQL node needs a dedicated scoped connection and a reviewed task-submission contract; do not reuse fixture credentials.
