#!/usr/bin/env bash
# Record every README GIF: scripts/demo/make_all.sh   (same settings as record.sh)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
"$REPO/.venv/bin/python" "$HERE/make_library.py" ${FORCE:+--force}
mapfile -t scenes < <(ls "$HERE/scenes" | sed 's/\.scene$//')
"$HERE/record.sh" "${scenes[@]}"
