#!/usr/bin/env bash
# Offline engine container QA. Explicitly fetch the pinned public image first if needed.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
image=docker.io/library/python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
d=$(mktemp -d /tmp/me-engineqa.XXXXXX)
cleanup() {
 if [ -s "$d/cid" ]; then podman rm -f -v "$(cat "$d/cid")" >/dev/null; fi
 rm -rf -- "$d"
}
trap cleanup EXIT
umask 022
mkdir -m 755 "$d/app"
git -c safe.directory="$root" -C "$root" archive HEAD | tar -x --no-same-owner -C "$d/app"
podman run --pull=never --cidfile "$d/cid" --network none --read-only --cap-drop=ALL \
 --security-opt=no-new-privileges --user 65532:65532 --memory=256m --cpus=0.5 --pids-limit=128 \
 --tmpfs /tmp:rw,mode=1777,size=128m -v "$d/app:/app:ro" -w /app "$image" \
 python -B -m unittest discover -s tests -p 'test_marketing_platform*.py' -v
podman inspect --format 'NETWORK={{.HostConfig.NetworkMode}} USER={{.Config.User}} READONLY={{.HostConfig.ReadonlyRootfs}}' "$(cat "$d/cid")"
echo ENGINE_CONTAINER_QA_OK
