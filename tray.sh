#!/usr/bin/env bash
# Started by the bar widget. runtime_check.py runs tray.py on the private runtime only when its
# receipt matches the current lock; otherwise it exits (3) and the widget retries after setup.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec /usr/bin/python3 -I "$source_dir/runtime_check.py" exec "$source_dir/tray.py"
