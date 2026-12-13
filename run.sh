#!/bin/sh
set -eu
exec podman run --rm -i --pull=never --network none --read-only --cap-drop=ALL --security-opt=no-new-privileges --user 65532:65532 --memory=1536m --cpus=2 --pids-limit=256 --tmpfs /tmp:rw,mode=1777,size=128m localhost/webactueel-marketing-combined:dev
