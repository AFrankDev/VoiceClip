# VoiceClip 0.0.2 (beta) — fixed issues

Release date: 2026-12-13 · License: Apache-2.0 · Package: `voiceclip_0.0.2_x86_64.deb`

VoiceClip 0.0.1 was tested on a single Ubuntu workstation. 0.0.2 is the
**cross-distribution release**: it targets every Linux desktop, not just the
one it was developed on.

---

## Fixed: global hotkey dead on non-Ubuntu / non-GNOME Linux

**Symptom:** on other distributions the shortcut (default `Ctrl+Alt+Space`)
did nothing at all, and re-recording a different combo in Settings didn't help.

**Cause:** the app only knew two ways to register a global hotkey — the
freedesktop *GlobalShortcuts portal* (missing or unimplemented on many
minimal and window-manager setups) and GNOME's `gsettings` schema (absent on
KDE, XFCE, Cinnamon, MATE, …). When both were unavailable the hotkey was
simply "not bound", with no other option.

**Fix — four backends, chosen automatically for your session:**

| Order | Backend | Covers |
|---|---|---|
| 1 | Desktop portal (`org.freedesktop.portal.GlobalShortcuts`) | GNOME, KDE Plasma, modern Wayland desktops |
| 2 | GNOME settings-daemon keybinding | GNOME without a working portal; binding persists in system settings |
| 3 | X11 root-window grab (`XGrabKey`) | **any X11 session** — XFCE, Cinnamon, MATE, LXQt, i3, … (no permissions needed) |
| 4 | evdev (`/dev/input` listener) | **universal fallback** — works on every distro and both X11/Wayland, pure stdlib |

- The X11 grab is deliberately **skipped on Wayland** (XWayland reports the
  grab as successful but hardware keys never reach it — a silent trap).
- The portal path now has timeouts (a half-implemented portal can no longer
  hang startup).
- Re-recording a hotkey in Settings re-runs the whole chain, so a previously
  unbound session can recover (e.g. after fixing permissions).
- Settings now shows **which** backend bound the hotkey
  (`portal` / `gnome` / `x11` / `evdev`) for easy debugging.
- **evdev note:** it is a passive listener — your desktop also receives the
  key press (harmless for combos like `Ctrl+Alt+Space`). Only the configured
  combination is ever matched; no other keystroke is stored or logged.
  It needs read access to `/dev/input`: if the status shows a permission
  error, run `sudo usermod -aG input $USER`, log out and back in, and press
  Apply in Settings again.

## Fixed: window "opens full screen" / set dimensions ignored

**Symptom:** on some window managers the main window came up maximized and
the fixed 580×560 size we set was never applied.

**Cause:** the app froze its window size to whatever the window manager
*happened to map first* — if that was a maximized/tiled geometry, the oversized
size was locked in permanently (and the window was made non-resizable).

**Fix:** the measured size is now clamped against the real monitor before it
is frozen — anything taking more than 80% of the screen is reset to the
default 580×560 (and unmaximized). Dialog windows get the same clamp.

## Fixed: wrong sizing/placement on 1080p → 8K, HiDPI, multi-monitor, Wayland

**Symptom:** the dictation popup and dialogs appeared in the wrong place on
screens other than the developer's 1080p monitor; saved popup positions from
one resolution broke another.

**Cause:** screen dimensions came from an X11-only query that fell back to a
hardcoded **1920×1080** whenever it failed (no X server, no python-xlib,
Wayland, …), was cached forever, ignored HiDPI scale factors and
per-monitor geometry.

**Fix:** a new portable `screeninfo` module reads the monitor the window is
actually on through GDK — correct on X11 **and** Wayland, per-monitor, with
scale factors, no permanent caching. The popup anchors to the right monitor,
saved positions are clamped into the current screen (a 1080p position can no
longer land off-screen on 4K), and all size math is done in logical pixels.

---

## Also included in 0.0.2

(0.0.1 was never published to GitHub, so these ship for the first time:)

- **Real-time transcription for offline models** (Whisper / Parakeet): speech
  is committed in blocks and only a bounded window is decoded per update —
  constant ~1–2 s update cadence for any session length (previously updates
  slowed down the longer you spoke), stop-to-final under 1 s (was 6–17 s),
  with 100% word accuracy on the regression clip.
- **Settings language is enforced**: pinning a language forces the output
  script (no more stray Chinese/Japanese/Cyrillic for English speech); Auto
  mode locks onto a detected language for the whole dictation.
- **Apache-2.0 licensing** with a `NOTICE` file and full third-party
  attribution shipped in the package (`/usr/share/doc/voiceclip/`).
- **Beta label** in the About dialog, status bar and `voiceclip --version`.
- Self-contained `.deb` with all runtime dependencies, default English model,
  icons and menu entry bundled.

## Known limitations

- On **pure Wayland** (no XWayland) GTK4 applications cannot set absolute
  window positions, so the popup appears wherever the compositor places it
  when dragged-position recall is unavailable. GNOME/KDE/X11 sessions are
  unaffected.
- The X11 grab and evdev backends were unit- and XTEST-verified on the
  development machine; testing on a physical X11 distribution and on a
  machine with `input`-group access is recommended — the backend chain
  degrades safely (clear status message) if a backend cannot run.
