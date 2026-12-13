#!/bin/sh
# Four isolated test processes. No public ports, external network or credentials.
set -eu
IMAGE=$(printenv SANDBOX_IMAGE || true)
ENGINE=$(printenv CONTAINER_ENGINE || true)
if [ -z "$IMAGE" ]; then IMAGE=localhost/webactueel-google-sandbox:0.1.0; fi
if [ -z "$ENGINE" ]; then ENGINE=podman; fi
run() {
 entry=$1; pypath=$2; shift 2
 "$ENGINE" run --rm --pull=never --network none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --user 65532:65532 --memory=1536m --cpus=2 --pids-limit=256 \
  --tmpfs /tmp:rw,mode=1777,size=128m --workdir /tmp --entrypoint "$entry" \
  --env "PYTHONPATH=$pypath" "$IMAGE" "$@"
}
run node /opt/marketing /sandbox/stateful.mjs
run python /opt/ads-deps:/opt/marketing:/sandbox -B /sandbox/proto_qa.py
run python /opt/ads-deps:/opt/marketing:/sandbox -B /sandbox/rest_qa.py
run python /opt/ecommerce-deps:/opt/marketing:/sandbox -B /sandbox/mcp_qa.py

# Test every original MCP handler using synthetic transport adapters. No live gateway
# configuration or account permissions are changed; no provider egress is possible.
"$ENGINE" run --rm --pull=never --network none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges --user 65532:65532 --memory=2048m --cpus=2 --pids-limit=256 \
  --tmpfs /tmp:rw,mode=1777,size=128m --workdir /tmp --entrypoint python \
  --env PYTHONPATH=/opt/ecommerce-deps:/opt/marketing:/routeqa "$IMAGE" -B /routeqa/run.py
