# DeskWah

> *Episode Zero: One day, you received a mysterious gift.*

[![Download for Windows](https://img.shields.io/github/v/release/ArKenDesuWah/deskwah?label=Download%20for%20Windows&style=for-the-badge&color=f3b85e&labelColor=3c2a54)](https://github.com/ArKenDesuWah/deskwah/releases/latest)
[![CI](https://img.shields.io/github/actions/workflow/status/ArKenDesuWah/deskwah/ci.yml?branch=main&style=for-the-badge&label=CI)](https://github.com/ArKenDesuWah/deskwah/actions/workflows/ci.yml)
[![Windows 10 / 11](https://img.shields.io/badge/Windows-10%20%2F%2011-5c4683?style=for-the-badge)](https://github.com/ArKenDesuWah/deskwah/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-dcd0f8?style=for-the-badge&labelColor=2c1f3a)](LICENSE)

<!-- EP0 Hero GIF: DeskWah-EP0-Gift.gif -->
<p align="center">
  <a href="https://github.com/ArKenDesuWah/deskwah/releases/latest">
    <img width="240" height="220" alt="DeskWah Episode Zero — Mysterious Purple-and-Gold Gift Box" src="https://github.com/user-attachments/assets/1e1b2ef5-ddce-45cd-bfd5-eb80b84b8d1c" />
  </a>
</p>

**DeskWah** is a lightweight, open-source Windows desktop toy built with Python 3.13 and PySide6.

A purple-and-gold gift box sits quietly above your taskbar and inside your system tray—completely silent, portable, and writing nothing to your Windows Registry.

---

## Preview

<!-- EP0 PV: DeskWah-EP0-PV.mp4 -->

https://github.com/user-attachments/assets/fa61ff7f-4b66-4e39-801e-f4463c65df7a

## Download & Quick Start (Windows 10/11)

1. Download `DeskWah-ep0-v1.0.0.exe` directly (or `DeskWah-ep0-v1.0.0-windows-x64.zip`, which also includes the license notices) from [GitHub Releases](https://github.com/ArKenDesuWah/deskwah/releases/latest).
2. Place `DeskWah-ep0-v1.0.0.exe` anywhere you like — if you downloaded the zip, extract it first (single standalone executable, no extra runtime folders required).
3. Double-click the purple-and-gold gift (`DeskWah-ep0-v1.0.0.exe`). A floating gift box appears above your Windows taskbar, and a small gift icon stays ready in your system tray:
   - **Click the gift box** to trigger a gacha **`POP!`** that launches a real physics cookie onto your taskbar ledge — click as many times as you want, with no limit! **Hold the gift box with the left button and right-click (or hold right-click)** to rain cookies mid-air, **juggle cookies like ping-pong** off its bouncy lid (live score pill + saved `BEST` high score that resets the current streak when any juggled cookie hits the ground — add more cookies to raise the challenge!), or toss the box itself to watch it thud back onto the taskbar.
   - **Drag, flick, and throw** cookies across your screen: they bounce off screen edges and the solid gift box, stack on top of its lid (and hop off when you pop it!), roll along the taskbar, bump into sleeping cookies to wake them up, and go to sleep when still for 0% idle CPU.
   - **Move cookies between desk & system tray**: drag any desktop cookie into the bottom-right taskbar corner (it glows warm gold and shrinks) or right-click **`Put in tray`** to tuck it away with bite marks intact; **middle-click** the gift box or tray gift icon (or toggle **`Drop into tray`**) to pop cookies straight into the tray; **middle-click** any tray cookie (or right-click **`Take out`**) to pop it right back onto the taskbar!
   - **Hover over the gift box** to reveal **`▾` (`Keep in tray`)** — shrinks and tucks the box away into your system tray (or simply drag the gift box itself into the bottom-right taskbar corner! Left-click the tray gift icon anytime to bring it back) — and **`×` (`Yeet it into the void` / `BAKU BAKU! then yeet it into the void`)** to launch the gift box spinning into a purple-and-gold void portal and exit (automatically triggering **`BAKU BAKU!`** to munch away any remaining cookies at the same time!).
   - **Left-click** any cookie 4 times to eat it bite by bite (with crumb bursts and a little hop!), or **right-click → `Paku Paku`** (**`BAKU BAKU!`** when 2+ cookies are out) to munch them away.

> **Windows SmartScreen Note**
> Pre-built binaries are currently unsigned and compiled directly via GitHub Actions. If Windows SmartScreen appears on first launch, click **More info → Run anyway**, verify the archive against `SHA256SUMS.txt`, or build from source below.

## Features

- **Gacha `POP!` gift-box dispenser & persistent tray icon**: `DeskWah.exe` opens a borderless, draggable purple-and-gold gift box above your taskbar while keeping a quiet matching icon in the system tray (left-click it to toggle the box open or tucked away, right-click for `Keep in tray` / `Open gift box`, `Paku Paku`, or `Yeet it into the void` / `BAKU BAKU! then yeet it into the void`). Completely silent — no console window, no system alerts or sounds, and zero Windows Registry writes.
- **Unlimited taskbar physics cookies**: Every cookie pops straight out of the box mouth with gravity, wall/ceiling bounce, taskbar rolling spin, cookie-to-cookie elastic bumps, grab-and-throw flick velocity, and sleep-when-idle simulation. Launching `DeskWah.exe` again signals the running process over a per-user local socket to re-open the box and pop another cookie — no duplicate background processes!
- **Bite-by-bite eating & `Paku Paku`**: Left-click any cookie to take a bite with a crumb burst and hop (`You dropped a cookie here...` → `You took a bite...` → `Halfway gone...` → `Just one bite left...` → gone!), right-click **`Paku Paku`** to munch that cookie away, or **`BAKU BAKU!`** (appears when 2+ cookies are out) to munch them all while keeping the gift box ready.
- **Self-test ready**: `DeskWah.exe --self-test [report.txt]` verifies bundled modules, default profile, menu model, multi-size icon assets, and physics simulation settling without touching your desktop or tray.

## Development

Requirements: Windows 10/11, Python 3.13+, and [`uv`](https://docs.astral.sh/uv/).

```powershell
uv sync
uv run deskwah
```

Run automated tests and compile checks:

```powershell
uv run pytest
uv run python -m compileall -q src tests
```

Regenerate the multi-size gift-box executable icon (`src/deskwah/assets/deskwah.ico`):

```powershell
uv run python -m deskwah.ui.app_icon
```

## Packaging (Windows standalone onefile)

```powershell
uv run pyinstaller --noconfirm packaging/deskwah.spec
Start-Process -Wait -PassThru .\dist\DeskWah.exe -ArgumentList "--self-test", "report.txt"
```

This produces a single standalone `dist\DeskWah.exe` (bundling `LICENSE`, `NOTICE.md`, `THIRD_PARTY_LICENSES.md`, and `deskwah.ico`). Zip it with the license notices to share.

## License & Notices

> **Unofficial Fan Project Disclaimer**
> DeskWah is an unofficial, free, non-commercial fan-made project inspired by *hololive production* / *Ninomae Ina'nis* community memes. It is **not** affiliated with, endorsed by, or officially connected to COVER Corporation or hololive production. See [NOTICE.md](NOTICE.md) for full details.

- **Source code**: Licensed under the [MIT License](LICENSE).
- **Fan-derivative branding & copy**: Excluded from the MIT license; governed by [NOTICE.md](NOTICE.md) and COVER Corp. Derivative Works Guidelines.
- **Third-party libraries (PySide6 / Qt LGPL-3.0)**: See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
