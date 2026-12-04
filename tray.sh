#!/usr/bin/env bash
# Started by the bar widget. runtime_check.py takes the shared setup lock, then runs tray.py on
# the private runtime only when its receipt matches the current lock; tray.py keeps that lock
# while it runs. Otherwise it exits (3: setup needed, 4: setup running) and the widget retries.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec /usr/bin/python3 -I "$source_dir/runtime_check.py" exec "$source_dir/tray.py"
