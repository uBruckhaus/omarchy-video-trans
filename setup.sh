#!/usr/bin/env bash
set -euo pipefail
source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
for dependency in ffmpeg pactl quickshell; do
  command -v "$dependency" >/dev/null || { echo "Missing $dependency. Install with: omarchy pkg add ffmpeg libpulse quickshell" >&2; exit 1; }
done
command -v uv >/dev/null || { echo 'uv is needed to create an isolated Python 3.12 runtime. Install with: omarchy pkg add uv' >&2; exit 1; }

# runtime_check.py install, on the system Python, is the only runtime installer (the popup's
# guided setup runs this script too). Under one exclusive lock (~/.local/share/video-trans/
# .setup.lock; a second setup stops with "already running") it reads requirements.lock once
# into a private read-only snapshot, and unless the runtime's receipt matches that snapshot
# deletes the receipt and the runtime, builds it again with uv in a minimal allowlisted
# environment (no inherited UV_*, PIP_*, PYTHON*, VIRTUAL_ENV or CONDA_* variables; CPython
# 3.12.14, uv-managed and SHA256-checked, downloaded again into ~/.local/share/video-trans/python
# on every rebuild; `uv pip sync --require-hashes --only-binary :all: --reinstall SNAPSHOT`) and
# writes the receipt (setup policy + the snapshot's SHA256). It never runs the
# runtime's Python.
/usr/bin/python3 -I "$source_dir/runtime_check.py" install

bash "$source_dir/install-shortcuts.sh"
echo 'Video Trans runtime ready. Whisper downloads the selected speech model on first Start.'
