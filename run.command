#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$(pwd)/.tools/node/bin:${PATH}"
exec "$(pwd)/.venv/bin/python" "$(pwd)/launcher.py"
