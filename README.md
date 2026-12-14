<p align="center">
  <img src="assets/VoiceClip.png" alt="VoiceClip" width="420">
</p>

# VoiceClip: streaming speech-to-text dictation

[![Release](https://img.shields.io/github/v/release/AFrankDev/VoiceClip?include_prereleases&label=release&color=2ea043)](../../releases)
[![Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-4267f5)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20Windows-111111)
![Python 3.14+](https://img.shields.io/badge/python-3.14%2B-3776AB?logo=python&logoColor=white)

**[English](README.md) | [中文](README.zh-CN.md) | [Русский](README.ru.md)**

**[Download .deb](../../releases) · [Release notes](../../releases/tag/v0.0.2) · [Report an issue](../../issues)**

> **Beta software.** VoiceClip is in beta — core features work and are tested,
> but expect rough edges and possible breaking changes between releases.

> **0.0.2 is out — Linux and Windows.** VoiceClip runs on every Linux desktop
> (GNOME, KDE, XFCE, i3 and more) and now ships a Windows installer.
> [Release notes and downloads](../../releases/tag/v0.0.2)
>
> **Fully on-device.** Your voice never leaves your machine — no cloud,
> no accounts.

Lightweight, real-time speech-to-text dictation. Press one hotkey and
talk — text appears while you are still talking (a long speech never
makes you wait), press again and it lands in your clipboard.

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

## How it works

Press the hotkey once to start and again to stop — nothing waits for you to
finish talking. Here is the whole system: every stage, and the source file
behind it.

<p align="center">
  <img src="assets/architecture.svg" alt="VoiceClip architecture — interface, dictation core, audio-to-text pipeline, model catalog and packaging" width="100%">
</p>

Capture, noise reduction, the model and the clipboard all run on your device —
no cloud, no accounts.

## Requirements

- **Linux:** PipeWire (`pw-cat`) and GTK 4, Python 3.14+,
  `wl-clipboard` (Wayland) or `xclip` (X11) — the `.deb` bundles everything
  else
- **Windows:** nothing to install first — the setup is self-contained
  (Python is only needed if you build it yourself)

The global hotkey needs no extra setup on GNOME, KDE or X11 sessions. On
minimal/window-manager setups it falls back to evdev, which reads
`/dev/input` — if that is not permitted for your user, run
`sudo usermod -aG input $USER` and log out/in once (portal/GNOME/X11 backends
never need this).

## Install

**Linux** — grab `VoiceClip-Desktop-v0.0.2-Linux-x86_64.deb` from the
[Releases](../../releases) page — everything (app, dependencies, default
model, icons, menu entry) is bundled — then:

```sh
sudo dpkg -i VoiceClip-Desktop-v0.0.2-Linux-x86_64.deb
voiceclip
```

**Windows** — grab `VoiceClip-Desktop-v0.0.2-Windows-x64.exe` from the
[Releases](../../releases) page and double-click the setup. It installs
per-user (no admin needed) with Start Menu and desktop shortcuts, puts
`voiceclip` on your PATH, asks for microphone consent before installing,
and uninstalls from Settings -> Apps.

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

## Languages

Pick a language per session, or pin one in Settings.

- **English** — bundled, works offline
- **25 languages** — Parakeet v3
- **99 languages** — Whisper: Chinese, Russian, Spanish, German, French,
  Portuguese, Japanese, Korean, Italian, Arabic, Hindi, Turkish, Vietnamese,
  Polish and more

Pinning keeps the output script right — English gives Latin letters,
Chinese gives Chinese characters.

## Commands

```sh
voiceclip                 # open the app
voiceclip toggle          # start/stop dictation
voiceclip show            # show the window
voiceclip models          # open the Model Manager
voiceclip settings        # open Settings
voiceclip about           # open the About dialog
voiceclip status          # show state
voiceclip doctor          # diagnose hotkey, screen, tools on this machine
voiceclip selftest        # verify the shipped model
voiceclip quit            # exit the app
voiceclip --version       # print version
```

## Build from source

```sh
./install.sh                          # virtualenv + dependencies + launcher
tools/build_deb.sh                    # produce VoiceClip-Desktop-v0.0.2-Linux-x86_64.deb
```

`tools/build_deb.sh` packages the app, the vendored runtime dependencies and
the default model into a single self-contained `.deb`.

## License

Licensed under the Apache License, Version 2.0 — see [LICENSE](LICENSE) for the
full text and [NOTICE](NOTICE) for attribution of the bundled third-party
components (sherpa-onnx, CPython, python-xlib, and others).
