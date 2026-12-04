#!/usr/bin/env bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# check (for the notification) and exec both check the receipt under the shared setup lock;
# exec's descriptor stays open in gui.py for its whole life, so setup cannot rebuild under it.
status=0
/usr/bin/python3 -I "$source_dir/runtime_check.py" check || status=$?
if [ "$status" -eq 4 ]; then
  notify-send 'Video Trans: setup is already running' 'Wait until setup has finished, then try again.' || true
  exit 4
elif [ "$status" -ne 0 ]; then
  notify-send 'Video Trans: setup needed' "Run bash $source_dir/setup.sh" || true
  exit 1
fi
exec /usr/bin/python3 -I "$source_dir/runtime_check.py" exec "$source_dir/gui.py"
