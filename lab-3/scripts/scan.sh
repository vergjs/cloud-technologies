#!/usr/bin/env bash
# Один отчёт HIGH/CRITICAL на образ. Код 1 означает срабатывание порога CRITICAL.
set -euo pipefail
out=${SCAN_DIR:-lab-3/.run/scan}
mkdir -p "$out"
out=$(cd "$out" && pwd)
image=$1
name=$2
archive=$(mktemp "$out/image.XXXXXXXX")
trap 'rm -f "$archive"' EXIT
docker save -o "$archive" "$image"
if command -v trivy >/dev/null && [[ $(trivy --version | head -1) == 'Version: 0.77.0' ]]; then
    scanner=(trivy)
else
    scanner=(docker run --rm -v "$out:$out" -v lab3-trivy:/root/.cache/trivy aquasec/trivy:0.77.0)
fi
"${scanner[@]}" image --scanners vuln --severity HIGH,CRITICAL --format json \
    --output "$out/$name.json" --input "$archive"
jq -er --arg image "$image" '
  [.Results[]?.Vulnerabilities[]?] as $v |
  "\($image) HIGH=\([$v[] | select(.Severity=="HIGH")] | length) CRITICAL=\([$v[] | select(.Severity=="CRITICAL")] | length)"
' "$out/$name.json"
"${scanner[@]}" convert --severity CRITICAL --exit-code 1 --format table "$out/$name.json"
