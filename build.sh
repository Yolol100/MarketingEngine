#!/bin/sh
set -eu
cd "$(dirname "$0")"
git submodule update --init --recursive
test "$(git -C agent rev-parse HEAD)" = 298cdedbc7b73658a9c04f207fe098b2097e912a
test "$(git -C ads rev-parse HEAD)" = d4ad32ea7e575edc4110bb0d1a1e58798c15b0fb
test "$(git -C ecommerce rev-parse HEAD)" = 0711326ae8ace9f77c54562c5f0e01d6f5fde679
for p in agent ads ecommerce; do
  test -z "$(git -C "$p" status --porcelain --untracked-files=all)"
done
podman build --pull=missing -f Containerfile -t localhost/webactueel-marketing-combined:dev .
