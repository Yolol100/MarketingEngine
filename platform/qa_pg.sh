#!/usr/bin/env bash
# Run only on a dedicated QA host with the PostgreSQL image already present.
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
d=$(mktemp -d /tmp/me-pgqa.XXXXXX)
cleanup() {
  if [ -s "$d/cid" ]; then podman rm -f -v "$(cat "$d/cid")" >/dev/null; fi
  rm -rf -- "$d"
}
trap cleanup EXIT
podman run -d --pull=never --cidfile "$d/cid" --network none --user 70:70 \
  --cap-drop=ALL --security-opt=no-new-privileges --memory=256m --cpus=0.5 --pids-limit=128 \
  --read-only --tmpfs /var/lib/postgresql/data:rw,mode=1777,size=128m \
  --tmpfs /tmp:rw,mode=1777,size=16m -e PGDATA=/var/lib/postgresql/data/pgdata \
  --entrypoint /bin/sh docker.io/library/postgres:16-alpine \
  -c 'initdb -D "$PGDATA" -U qa_owner --auth-local=trust --auth-host=reject && exec postgres -D "$PGDATA" -c listen_addresses="" -c unix_socket_directories=/tmp' >/dev/null
c=$(cat "$d/cid")
for i in $(seq 1 25); do
  if podman exec "$c" pg_isready -h /tmp -U qa_owner -d postgres >/dev/null 2>&1; then break; fi
  sleep 1
done
podman exec "$c" pg_isready -h /tmp -U qa_owner -d postgres
podman exec "$c" createdb -h /tmp -U qa_owner qa
podman exec "$c" psql -h /tmp -X -At -U qa_owner -d qa -c 'show server_version'
for f in 001.sql 002.sql 003.sql 001.sql 002.sql 003.sql verify.sql verify_rls.sql verify_platform.sql; do
  echo "RUN $f"
  podman exec -i "$c" psql -h /tmp -X -qAt -v ON_ERROR_STOP=1 -U qa_owner -d qa < "$root/db/$f"
done
podman exec "$c" pg_dump -h /tmp -Fc -U qa_owner -d qa > "$d/qa.dump"
test -s "$d/qa.dump"
echo "BACKUP_BYTES $(wc -c < "$d/qa.dump")"
podman exec "$c" createdb -h /tmp -U qa_owner qa_restore
podman exec -i "$c" pg_restore -h /tmp --exit-on-error -U qa_owner -d qa_restore < "$d/qa.dump"
for f in verify.sql verify_rls.sql verify_platform.sql; do
  podman exec -i "$c" psql -h /tmp -X -qAt -v ON_ERROR_STOP=1 -U qa_owner -d qa_restore < "$root/db/$f"
done
echo BACKUP_RESTORE_QA_OK
