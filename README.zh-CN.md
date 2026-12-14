<p align="center">
  <img src="assets/VoiceClip.png" alt="VoiceClip" width="420">
</p>

# VoiceClip

[English](README.md) | **中文** | [Русский](README.ru.md)

> **测试版软件。** VoiceClip 目前是 beta 版——核心功能可用，也经过了测试，
> 但可能会有粗糙的地方，版本之间也可能有不兼容的改动。

> **0.0.2 已发布——Linux 和 Windows。** VoiceClip 可以在所有 Linux 桌面上
> 运行：GNOME、KDE、XFCE、i3 等，现在也提供 Windows 安装包。
> [发布说明与下载](../../releases/tag/v0.0.2)
>
> **完全在本机运行。** 你的声音不会离开这台电脑——没有云端，没有账号。

轻量、实时的语音转文字工具。按一下快捷键开口说话——文字在你说话的
同时就出现（再长的话也不会让你等），再按一下就进剪贴板。

- 说话时实时转写，波形随你的声音平滑起伏
- 屏幕顶部的浮动弹窗显示实时转写——你可以继续在别的窗口干活
- 顶栏图标：显示 / 开始停止听写 / 设置 / 退出
- 关掉窗口后应用缩到顶栏，快捷键照常工作
- 全局快捷键开始/停止——自动选择你的桌面支持的绑定方式（freedesktop
  portal、GNOME 设置、X11 根窗口抓取，或 evdev 兜底），可在设置里改
- 每次听写都会替换剪贴板里上一次的内容
- 输出自动排版：句首大写、句末加句点，不会是一串大写
- 实时多级降噪（高通滤波、AGC、回声消除、神经降噪、VAD），带讲座 / 会议 /
  访谈预设
- 内置精确的英文模型（70 MB），纯 CPU 运行，内存占用低
- 从内置目录装更多模型，或者直接粘贴任意 Hugging Face 模型链接

## 工作原理

按一次快捷键开始，再按一次结束——不需要等你说完。下面是整个系统：
每个阶段，以及它背后的源码文件。

<p align="center">
  <img src="assets/architecture.svg" alt="VoiceClip 架构——界面、听写核心、音频到文本管线、模型目录与打包" width="100%">
</p>

采集、降噪、模型和剪贴板全部在你的设备上运行——没有云端，没有账号。

## 系统要求

- **Linux：** PipeWire（`pw-cat`）和 GTK 4、Python 3.14+、
  `wl-clipboard`（Wayland）或 `xclip`（X11）——其余全部由 `.deb` 打包
- **Windows：** 无需预装任何东西——安装包自包含
  （只有自己构建时才需要 Python）

全局快捷键在 GNOME、KDE、X11 会话上不需要任何额外设置。在精简的窗口管理器
环境下会回退到 evdev（读取 `/dev/input`）——如果你的用户没有权限，运行
`sudo usermod -aG input $USER`，然后重新登录一次即可（portal/GNOME/X11
方式永远不需要这一步）。

## 安装

**Linux** —— 从 [Releases](../../releases) 页面下载
`VoiceClip-Desktop-v0.0.2-Linux-x86_64.deb`——应用、依赖、默认模型、
图标、菜单项全部打包在内——然后：

```sh
sudo dpkg -i VoiceClip-Desktop-v0.0.2-Linux-x86_64.deb
voiceclip
```

**Windows** —— 从 [Releases](../../releases) 页面下载
`VoiceClip-Desktop-v0.0.2-Windows-x64.exe`，双击安装。按用户安装
（不需要管理员权限），创建开始菜单和桌面快捷方式，把 `voiceclip` 加入
PATH，安装前会征求麦克风使用同意，从 设置 -> 应用 即可卸载。

想自己构建的话用 `tools/build_deb.sh`，或者在源码目录里运行 `./install.sh` 安装。

## 使用

| 操作 | 方式 |
|---|---|
| 开始/停止听写 | `Ctrl+Alt+Space`（可在设置里改） |
| 终端里同样操作 | `voiceclip toggle` |
| 后台弹窗 | 听写时自动出现 |
| 顶栏菜单 | 点顶栏的 VoiceClip 图标 |
| 切换/添加模型 | 应用菜单 -> 模型管理器 |
| 剪贴板 | 每次听写都会替换剪贴板里的旧内容 |

## 模型

| 模型 | 语言 | 大小 | 来源 |
|---|---|---|---|
| English (Best, 2025) - 默认内置 | 英语 | 71 MB | 内置 |
| Parakeet v3 | 25 种语言 | 640 MB | 内置目录 |
| Whisper Tiny / Base / Small / Medium / Large v3 | 99 种语言 | 100 MB – 1.7 GB | 内置目录 |

模型管理器里也可以粘贴 Hugging Face 链接（huggingface.co 或
hf-mirror.com）。仓库会先检查与引擎的兼容性（encoder + decoder + joiner
ONNX 和 tokens.txt），带进度下载，装之前再验证一次——不兼容的模型会被
明确拒绝。下载走国内镜像，不需要登录或 token，自动重试。

## 语言

按会话选择语言，或者在设置里固定一种。

- **英语** — 内置，开箱即用，离线可用
- **25 种语言** — Parakeet v3
- **99 种语言** — Whisper：中文、俄语、西班牙语、德语、法语、葡萄牙语、
  日语、韩语、意大利语、阿拉伯语、印地语、土耳其语、越南语、波兰语等

固定语言后输出文字的字符集也是对的——固定英语得到拉丁字母，固定中文得到
汉字。

## 命令

```sh
voiceclip                 # 打开应用
voiceclip toggle          # 开始/停止听写
voiceclip show            # 显示窗口
voiceclip models          # 打开模型管理器
voiceclip settings        # 打开设置
voiceclip about           # 打开关于对话框
voiceclip status          # 查看状态
voiceclip doctor          # 诊断本机的快捷键、屏幕、工具链
voiceclip selftest        # 校验内置模型
voiceclip quit            # 退出应用
voiceclip --version       # 打印版本
```

## 从源码构建

```sh
./install.sh                          # 虚拟环境 + 依赖 + 启动器
tools/build_deb.sh                    # 生成 VoiceClip-Desktop-v0.0.2-Linux-x86_64.deb
```

`tools/build_deb.sh` 会把应用、内置运行时依赖和默认模型打包成一个独立的
`.deb`。

## 许可证

基于 Apache License 2.0——完整文本见 [LICENSE](LICENSE)，打包的第三方组件
（sherpa-onnx、CPython、python-xlib 等）的署名见 [NOTICE](NOTICE)。
