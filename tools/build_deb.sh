#!/bin/bash
# Build VoiceClip-Desktop-v<version>-Linux-<arch>.deb - self-contained,
# one-command install:
#   sudo dpkg -i VoiceClip-Desktop-v0.0.2-Linux-x86_64.deb
set -e

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Single release version: dpkg control Version and the in-app display version
# (__version__ in voiceclip/__init__.py) both read 0.0.2. No revision tags.
VERSION="0.0.2"
ARCH="x86_64"
DPKG_ARCH="amd64"
PKG="VoiceClip-Desktop-v${VERSION}-Linux-${ARCH}"
SITE="$ROOT/.venv/lib/python3.14/site-packages"
STAGE="$(mktemp -d)/$PKG"

# Feedback links for the About dialog are packaging-time only: the source tree
# keeps PROJECT_GITHUB_URL / PROJECT_X_URL empty (no personal links in the
# repo), and the packaged .deb gets them from these two variables:
#   VC_GITHUB_URL=... VC_X_URL=... ./tools/build_deb.sh
VC_GITHUB_URL="${VC_GITHUB_URL:-}"
VC_X_URL="${VC_X_URL:-}"

echo "== building $PKG.deb =="
mkdir -p "$STAGE/DEBIAN" \
         "$STAGE/usr/lib/voiceclip" \
         "$STAGE/usr/bin" \
         "$STAGE/usr/share/applications" \
         "$STAGE/usr/share/icons/hicolor"

# --- application code, assets, vendored gi-cairo fallback ---
cp -r "$ROOT/voiceclip" "$STAGE/usr/lib/voiceclip/"
cp -r "$ROOT/assets"    "$STAGE/usr/lib/voiceclip/"
cp -r "$ROOT/vendor"    "$STAGE/usr/lib/voiceclip/"
find "$STAGE/usr/lib/voiceclip" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

# --- embed the feedback links into the staged copy only ---
sed -i "s|^PROJECT_GITHUB_URL = .*|PROJECT_GITHUB_URL = \"${VC_GITHUB_URL}\"|" \
    "$STAGE/usr/lib/voiceclip/voiceclip/app.py"
sed -i "s|^PROJECT_X_URL = .*|PROJECT_X_URL = \"${VC_X_URL}\"|" \
    "$STAGE/usr/lib/voiceclip/voiceclip/app.py"

# --- renamed interpreter alias so the process exe/comm read "voiceclip" (no python clue in task managers).
# Placed in its own subdir to avoid colliding with the voiceclip package directory at .../voiceclip/. ---
PYALIAS_SRC="$(command -v python3.14 || echo /usr/bin/python3.14)"
mkdir -p "$STAGE/usr/lib/voiceclip/pybin"
if [ -f "$PYALIAS_SRC" ]; then
  cp "$PYALIAS_SRC" "$STAGE/usr/lib/voiceclip/pybin/voiceclip"
  chmod 0755 "$STAGE/usr/lib/voiceclip/pybin/voiceclip"
fi

# --- renamed helper copies so task managers read 'voiceclip', not 'pw-cat' /
# --- 'wl-copy' / 'xclip'. Each in its own subdir (named exactly 'voiceclip') so
# --- audio.py and clipboard.py launch them by absolute path with no clue left.
mkdir -p "$STAGE/usr/lib/voiceclip/pybin/audio" \
         "$STAGE/usr/lib/voiceclip/pybin/wl" \
         "$STAGE/usr/lib/voiceclip/pybin/xc"
PW_SRC="$(command -v pw-cat || true)"
[ -n "$PW_SRC" ] && cp "$PW_SRC" "$STAGE/usr/lib/voiceclip/pybin/audio/voiceclip" && chmod 0755 "$STAGE/usr/lib/voiceclip/pybin/audio/voiceclip"
WL_SRC="$(command -v wl-copy || true)"
[ -n "$WL_SRC" ] && cp "$WL_SRC" "$STAGE/usr/lib/voiceclip/pybin/wl/voiceclip" && chmod 0755 "$STAGE/usr/lib/voiceclip/pybin/wl/voiceclip"
XC_SRC="$(command -v xclip || true)"
[ -n "$XC_SRC" ] && cp "$XC_SRC" "$STAGE/usr/lib/voiceclip/pybin/xc/voiceclip" && chmod 0755 "$STAGE/usr/lib/voiceclip/pybin/xc/voiceclip"

# --- vendored runtime dependencies (pure/pip wheels, no install step) ---
cp -r "$SITE/sherpa_onnx"        "$STAGE/usr/lib/voiceclip/"
cp -r "$SITE/sherpa_onnx.libs"   "$STAGE/usr/lib/voiceclip/"
cp -r "$SITE/dbus_next"          "$STAGE/usr/lib/voiceclip/"
cp -r "$SITE/Xlib"               "$STAGE/usr/lib/voiceclip/"
cp "$SITE/six.py"                "$STAGE/usr/lib/voiceclip/" 2>/dev/null || true

# --- the shipped default model (en-kroko-2025: A/B-tested winner with
# --- native punctuation/casing, ~1.8x faster) + selftest material ---
cp -r "$ROOT/models/en-kroko-2025" "$STAGE/usr/lib/voiceclip/models_tmp"
mkdir -p "$STAGE/usr/lib/voiceclip/models"
mv "$STAGE/usr/lib/voiceclip/models_tmp" "$STAGE/usr/lib/voiceclip/models/en-kroko-2025"

# --- launcher ---
# cd / before -m: Python puts CWD first on sys.path, so running `voiceclip`
# from a directory that contains a voiceclip/ source tree would silently run
# THAT instead of the installed app (bug seen 2026-12-07: About lost its
# links because cwd was the source checkout). Neutralize cwd.
cat > "$STAGE/usr/bin/voiceclip" <<'EOF'
#!/bin/sh
cd / || exit 1
PYTHONPATH="/usr/lib/voiceclip${PYTHONPATH:+:$PYTHONPATH}" exec /usr/lib/voiceclip/pybin/voiceclip -m voiceclip "$@"
EOF
chmod 0755 "$STAGE/usr/bin/voiceclip"

# --- icons + menu entry ---
cp -r "$ROOT/assets/icons/hicolor/." "$STAGE/usr/share/icons/hicolor/"
cp "$ROOT/data/voiceclip.desktop" "$STAGE/usr/share/applications/"

# --- About-dialog brand icons (GitHub/X svg+png): packaging-time only.
# They are NOT part of the source tree (../release-assets/brand), same policy
# as the feedback links above - the published repo carries neither.
BRAND_SRC="$(cd "$ROOT/.." && pwd)/release-assets/brand"
if [ -d "$BRAND_SRC" ]; then
  mkdir -p "$STAGE/usr/lib/voiceclip/assets/brand"
  cp "$BRAND_SRC"/* "$STAGE/usr/lib/voiceclip/assets/brand/"
fi

# --- license / attribution (Debian policy: /usr/share/doc/<pkg>/) ---
# Upstream license (Apache-2.0), the NOTICE with bundled-component credits,
# and the actual license texts shipped by the vendored dependencies.
DOC="$STAGE/usr/share/doc/voiceclip"
mkdir -p "$DOC/licenses"
cp "$ROOT/LICENSE" "$DOC/Apache-2.0.txt"
[ -f "$ROOT/NOTICE" ] && cp "$ROOT/NOTICE" "$DOC/NOTICE"
for spec in \
    "sherpa_onnx-*.dist-info/licenses/LICENSE:sherpa-onnx" \
    "dbus_next-*.dist-info/LICENSE:dbus_next" \
    "python_xlib-*.dist-info/LICENSE:python-xlib" \
    "six-*.dist-info/LICENSE:six"; do
  pattern="${spec%%:*}"
  name="${spec##*:}"
  hit=$(ls "$SITE"/$pattern 2>/dev/null | head -1)
  [ -n "$hit" ] && cp "$hit" "$DOC/licenses/$name.txt"
done
cat > "$DOC/copyright" <<'EOF'
VoiceClip - lightweight speech-to-text dictation for Linux
Copyright 2026 AFrankDev

Upstream license: Apache License, Version 2.0
The full license text is in Apache-2.0.txt next to this file.

This package bundles third-party components; see the NOTICE file next to
this file for the list and the license of each one. Their license texts
are in the licenses/ directory next to this file. Components that are
declared as system dependencies in the package control file (GTK 4,
GLib, PipeWire runtime, Python 3) are not bundled here and are provided
by the distribution under their own licenses.
EOF

# --- control ---
cat > "$STAGE/DEBIAN/control" <<EOF
Package: voiceclip
Version: ${VERSION}
Section: sound
Priority: optional
Architecture: ${DPKG_ARCH}
Maintainer: VoiceClip <voiceclip@local>
Installed-Size: $(du -sk "$STAGE/usr" | cut -f1)
Depends: python3 (>= 3.14), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, libgtk-4-1, pipewire-bin, wl-clipboard | xclip
Description: Lightweight streaming speech-to-text dictation for Linux
 Press a hotkey, speak, and the text lands in your clipboard while you
 talk. Ships with a small English model, supports additional models
 downloaded from Hugging Face mirrors. Runs on CPU with low memory use.
 Includes real-time multi-stage noise reduction (high-pass, AGC, echo
 cancellation, neural denoise, VAD) with lecture/meeting/interview presets.
EOF

dpkg-deb --build --root-owner-group "$STAGE" "$ROOT/$PKG.deb"
echo "== done: $ROOT/$PKG.deb =="
ls -lh "$ROOT/$PKG.deb"
