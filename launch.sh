#!/usr/bin/env bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# check (for the notification) and exec both check the receipt under the shared setup lock;
# exec's descriptor stays open in gui.py for its whole life, so setup cannot rebuild under it.
if ! /usr/bin/python3 -I "$source_dir/runtime_check.py" check; then
  notify-send 'Video Trans: setup needed' "Run bash $source_dir/setup.sh" || true
  exit 1
fi
exec /usr/bin/python3 -I "$source_dir/runtime_check.py" exec "$source_dir/gui.py"
