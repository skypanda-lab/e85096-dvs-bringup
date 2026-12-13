#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -c 'import platform, sys, numpy; assert platform.machine() == "aarch64" and sys.version_info[:2] == (3, 11), "Requires Debian ARM64 with Python 3.11 and NumPy"'
libs=$(mktemp -d)
trap 'rm -rf -- "$libs"' EXIT
for wheel in board-wheels/*.whl; do
    python3 -m zipfile -e "$wheel" "$libs"
done
export PYTHONPATH="$libs${PYTHONPATH:+:$PYTHONPATH}"
modprobe fimc-is
modprobe is-cis-ov5647
frames=${1:-0}
rotate=${2:-180}
if [ "$#" -gt 0 ]; then shift; fi
if [ "$#" -gt 0 ]; then shift; fi
python3 ov5647-cap-yolo.py --yolo -W 640 -H 480 -b 8 -n "$frames" --rotate "$rotate" "$@"
