#!/bin/sh
# VoiceClip installer (no root required)
set -e

ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV="$ROOT/.venv"
MIRROR="https://pypi.tuna.tsinghua.edu.cn/simple"

echo "== VoiceClip install =="

# --- virtual environment ---
if [ ! -x "$VENV/bin/python" ]; then
    if python3 -c "import ensurepip" >/dev/null 2>&1; then
        python3 -m venv "$VENV"
    else
        python3 -m virtualenv --system-site-packages "$VENV" 2>/dev/null \
            || python3 -m virtualenv "$VENV"
    fi
fi
# GTK/PyGObject come from the system; add the venv on top of it
"$VENV/bin/python" -c "import sys; print(sys.prefix)" >/dev/null
if ! "$VENV/bin/python" -c "import gi" >/dev/null 2>&1; then
    rm -rf "$VENV"
    python3 -m virtualenv --system-site-packages "$VENV"
fi

echo "-- installing Python dependencies (domestic mirror)"
"$VENV/bin/pip" install -q -r "$ROOT/requirements.txt" -i "$MIRROR"

# --- icons ---
if [ ! -f "$ROOT/assets/logo-128.png" ]; then
    echo "-- generating icons"
    "$VENV/bin/python" "$ROOT/tools/make_icons.py"
fi

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
BIN_DIR="$HOME/.local/bin"
mkdir -p "$BIN_DIR"

echo "-- installing launcher to $BIN_DIR/voiceclip"
cat > "$BIN_DIR/voiceclip" <<LAUNCHER
#!/bin/sh
# cd into the checkout: CWD is first on sys.path for -m, so running from an
# unrelated directory that happens to contain voiceclip/ would shadow this.
cd "$ROOT" || exit 1
export PYTHONPATH="$ROOT\${PYTHONPATH:+:\$PYTHONPATH}"
exec "$VENV/bin/python" -m voiceclip "\$@"
LAUNCHER
chmod +x "$BIN_DIR/voiceclip"

echo "-- installing icons and menu entry"
for SIZE in 512 256 128 64 48 32; do
    DIR="$DATA_HOME/icons/hicolor/${SIZE}x${SIZE}/apps"
    mkdir -p "$DIR"
    cp -f "$ROOT/assets/logo-${SIZE}.png" "$DIR/voiceclip.png" 2>/dev/null || true
done
mkdir -p "$DATA_HOME/applications"
cp -f "$ROOT/data/voiceclip.desktop" "$DATA_HOME/applications/voiceclip.desktop"

# --- runtime prerequisites ---
MISSING=""
command -v pw-cat >/dev/null 2>&1 || MISSING="$MISSING pw-cat"
command -v wl-copy >/dev/null 2>&1 || command -v xclip >/dev/null 2>&1 || MISSING="$MISSING wl-clipboard(or-xclip)"
if [ -n "$MISSING" ]; then
    echo "!! missing:$MISSING"
    echo "   install with: sudo apt install pipewire-bin wl-clipboard"
fi

echo ""
echo "== done =="
echo "start:      voiceclip"
echo "dictate:    voiceclip toggle   (or the global hotkey)"
echo "model list: open the app menu -> Model Manager"
