#!/usr/bin/env bash
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# The system's Tk draws smooth text; the one in uv's own Python does not.
if /usr/bin/python3 -c 'import tkinter' &>/dev/null; then
    export UV_PYTHON=/usr/bin/python3
fi

if command -v uv &>/dev/null; then
    exec uv run --project "$SCRIPT_DIR" python "$SCRIPT_DIR/main.py" "$@"
elif [ -f "$SCRIPT_DIR/.venv/bin/python" ]; then
    exec "$SCRIPT_DIR/.venv/bin/python" "$SCRIPT_DIR/main.py" "$@"
else
    echo "Virtual environment not detected. Running install_linux.sh..."
    bash "$SCRIPT_DIR/install_linux.sh"
    exec "$SCRIPT_DIR/.venv/bin/python" "$SCRIPT_DIR/main.py" "$@"
fi
