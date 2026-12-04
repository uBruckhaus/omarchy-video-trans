#!/usr/bin/env bash
# The bridge (status, setup, settings, controller socket) is standard library only and always
# runs on the system Python; it starts the controller on the private runtime only after
# runtime_check.hold() took the shared setup lock and then accepted the runtime's receipt
# (bridge.py); the controller inherits that lock.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec /usr/bin/python3 "$source_dir/bridge.py" "$@"
