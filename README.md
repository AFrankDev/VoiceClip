# VoiceClip

> **Beta software.** VoiceClip is in beta — core features work and are tested,
> but expect rough edges and possible breaking changes between releases.

> **Now at 0.0.2 — the cross-distribution release.** Works on every Linux
> desktop (GNOME, KDE, XFCE, i3, and more), not just the machine it was
> developed on. [Release notes and downloads](../../releases/tag/v0.0.2)

> **Windows version coming very soon.** Linux builds are available today; the
> native Windows build is the next milestone.

> **Your voice never leaves your device.** No cloud, no accounts — your
> meetings and lectures are transcribed on-device and stay there.

Lightweight streaming speech-to-text dictation for Linux. Press one hotkey,
speak, press again — the text lands in your clipboard while you talk.

## Demo

![VoiceClip in action: live transcript while speaking](media/screenshot.png)

- Live transcription while you speak, with a smooth frequency waveform that
  moves with your voice
- Floating popup at the top of the screen shows the live transcript — keep
  working in other windows
- Top-bar icon with the VoiceClip logo: Show / Toggle dictation / Settings / Quit
- Closing the window shrinks the app to the top bar; the hotkey keeps working
- Global hotkey start/stop — binds through whichever mechanism your desktop
  provides (freedesktop portal on GNOME/KDE/modern Wayland, GNOME settings,
  an X11 root grab, or evdev as the universal fallback), changeable in Settings
- Newest dictation always replaces the previous clipboard content
- Readable output: sentence casing and full stops instead of ALL CAPS
- Real-time multi-stage noise reduction (high-pass, AGC, echo cancellation,
  neural denoise, VAD) with lecture / meeting / interview presets
- Ships with the accurate English model (70 MB), runs on CPU with low memory use
- Install more models from the built-in catalog or by pasting any Hugging Face
  model link

## Requirements

- Linux with PipeWire (`pw-cat`) and GTK 4
- Python 3.14+
- `wl-clipboard` (Wayland) or `xclip` (X11)

The global hotkey needs no extra setup on GNOME, KDE or X11 sessions. On
minimal/window-manager setups it falls back to evdev, which reads
`/dev/input` — if that is not permitted for your user, run
`sudo usermod -aG input $USER` and log out/in once (portal/GNOME/X11 backends
never need this).

## Install

Grab `voiceclip_0.0.2_x86_64.deb` from the [Releases](../../releases) page —
everything (app, dependencies, default model, icons, menu entry) is bundled —
then:

```sh
sudo dpkg -i voiceclip_0.0.2_x86_64.deb
voiceclip
```

Build the package with `tools/build_deb.sh`, or install from a source
checkout with `./install.sh`.

## Use

| Action | How |
|---|---|
| Start/stop dictation | `Ctrl+Alt+Space` (change it in Settings) |
| Same from terminal | `voiceclip toggle` |
| Background popup | appears automatically while dictating |
| Top-bar menu | click the VoiceClip icon in the top bar |
| Switch / add models | App menu -> Model Manager |
| Clipboard | Each new dictation replaces the old clipboard text |

## Models

| Model | Language | Size | Source |
|---|---|---|---|
| English (Best, 2025) - shipped default | English | 71 MB | bundled |
| Parakeet v3 | 25 languages | 640 MB | built-in catalog |
| Whisper Tiny / Base / Small / Medium / Large v3 | 99 languages | 100 MB – 1.7 GB | built-in catalog |

In the Model Manager you can also paste a Hugging Face link (huggingface.co or
hf-mirror.com). The repo is checked for compatibility with the engine
(encoder + decoder + joiner ONNX and tokens.txt), downloaded with progress,
and verified against the engine before it is installed — incompatible models
are rejected with a clear message. Downloads use a domestic mirror, no login
or token needed, with automatic retries.

## Commands

```sh
voiceclip                 # open the app
voiceclip toggle          # start/stop dictation
voiceclip show            # show the window
voiceclip models          # open the Model Manager
voiceclip settings        # open Settings
voiceclip about           # open the About dialog
voiceclip status          # show state
voiceclip selftest        # verify the shipped model
voiceclip quit            # exit the app
voiceclip --version       # print version
```

## Build from source

```sh
./install.sh                          # virtualenv + dependencies + launcher
tools/build_deb.sh                    # produce voiceclip_0.0.2_x86_64.deb
```

`tools/build_deb.sh` packages the app, the vendored runtime dependencies and
the default model into a single self-contained `.deb`.

## License

Licensed under the Apache License, Version 2.0 — see [LICENSE](LICENSE) for the
full text and [NOTICE](NOTICE) for attribution of the bundled third-party
components (sherpa-onnx, CPython, python-xlib, and others).
