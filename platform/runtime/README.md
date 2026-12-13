# Internal staging worker

This service is intentionally restricted to the synthetic `qa_tenant`. It exposes only GET `/health` and POST `/tick` on the internal Podman network. Do not publish a host port or attach a public reverse proxy. The n8n container is already attached to `webactueel-test-network`, which is marked internal.

The worker runs as UID 65532, with a read-only root filesystem, no Linux capabilities, no-new-privileges and fixed CPU/memory/PID limits. PostgreSQL 16 runs as UID 70 on the same internal network, without a published port, using a persistent Podman volume and SCRAM authentication. The worker connects as `me_worker`, then assumes the no-login `me_tenant_qa_tenant` role. That role can only read the synthetic tenant and operate its fixed task/report/audit tables. No Google credentials, API transport, campaigns, customer data, emails or budget changes are available to this service.

Create two Podman secrets named `me-pg-owner-password` and `me-pg-worker-password`. Use the owner secret as `POSTGRES_PASSWORD_FILE` and mount the worker secret at `/run/secrets/me-pg-worker-password` in both the database (during provisioning) and worker containers. Apply migrations 001-003, then `provision.sql` as the database owner. Do not pass secret values in commands, logs, workflow parameters or source files.

n8n is the sole timer. Its draft workflow has a 15-minute Schedule Trigger and a Manual Trigger; both call the fixed offline tick. The workflow remains unpublished until live provider grants and the full review are complete. Manual test executions write only synthetic offline report-plan counts and task receipts to this staging database. Repeated calls use unique tenant/task/slot keys and cannot replay a completed task.

The report counts (73, 35 Ads, 22 GA4, 14 GSC, 2 GTM) are offline request-plan coverage, not live provider performance metrics. Every response explicitly says `OFFLINE_ONLY` and `live_status=NOT_RUN`.

Build with the pinned Python base image and `requirements-runtime.txt`. Never add provider secrets to the image or source tree.
