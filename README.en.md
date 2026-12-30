<div align="center">

<img src="docs/assets/macker-logo.svg" alt="Macker Logo" width="88" height="88">

# Macker

Native Windows 10/11 Macro Recorder and Auto Clicker with a visual timeline, simultaneous Hardware Scan Code keys, and safe focus guard.

[Português (BR)](README.md) | **English (US)**

[![CI](https://github.com/brunogmanhaes-cell/Macker/actions/workflows/ci.yml/badge.svg)](https://github.com/brunogmanhaes-cell/Macker/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/brunogmanhaes-cell/Macker?label=Release)](https://github.com/brunogmanhaes-cell/Macker/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/brunogmanhaes-cell/Macker/total?label=Downloads)](https://github.com/brunogmanhaes-cell/Macker/releases)
[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)](LICENSE)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D6?logo=windows&logoColor=white)
[![GitHub Pages](https://img.shields.io/badge/Landing%20Page-GitHub%20Pages-222222?logo=githubpages&logoColor=white)](https://brunogmanhaes-cell.github.io/Macker/)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)

**[Download Latest Release](https://github.com/brunogmanhaes-cell/Macker/releases/latest)** · **[Official Landing Page](https://brunogmanhaes-cell.github.io/Macker/)** · **[Changelog](CHANGELOG.md)**

</div>

---

**Macker** (`v3.6.0`) is a native desktop **Macro Recorder** and **Auto Clicker** for Windows 10/11 written in Python (`PySide6` + Win32 API via `ctypes`), built for repetitive task automation and farming games with sub-millisecond timing, stuck-key protection, and an adaptive interface.

> **Development transparency:** this project was written **100% with AI** under human architectural direction and rigorous verification — including **dual independent technical audits**, **406+ automated tests (`pytest`)**, static analysis (`ruff` + `mypy`), and continuous integration on GitHub Actions.

## Table of Contents

- [Visual Gallery](#visual-gallery)
- [Key Features](#key-features)
- [Macker vs. Common Recorders](#macker-vs-common-recorders)
- [Windows Installation](#windows-installation)
- [Requirements](#requirements)
- [Source Code and Tests](#source-code-and-tests)
- [Real Benchmarks](#real-benchmarks)
- [Responsible Use and Governance](#responsible-use-and-governance)
- [License and Third-Party Notices](#license-and-third-party-notices)

---

## Visual Gallery

Real screenshots of the **English (US)** interface (rendered automatically from the live application):

| Visual Timeline (Gantt / Piano Roll) | Auto Clicker and Auto Key Presser |
| :---: | :---: |
| ![Macker visual timeline with simultaneous keys](docs/assets/preview-timeline-en.png) | ![Macker Auto Clicker and Auto Key Presser](docs/assets/preview-clicker-en.png) |
| Simultaneous key editing, zoom, `10 ms` snap, and single-step drag `Undo`/`Redo` | Down to `10 ms` clicks, Hold-to-Run, jitter, and fullscreen crosshair picker |

| Native Themes and WCAG Editor | Command Palette (`Ctrl+K`) |
| :---: | :---: |
| ![Macker native visual themes and WCAG editor](docs/assets/preview-themes-en.png) | ![Macker Ctrl+K Command Palette](docs/assets/preview-palette-en.png) |
| 8 high-contrast native themes + custom WCAG-validated themes | Instant keyboard navigation across actions, macros, and profiles |

<div align="center">

![Macker floating Picture-in-Picture mode](docs/assets/preview-pip-en.png)

*Floating `Always-on-Top` Picture-in-Picture (PiP) mode with a quick `Macro | Clicker` switch and safe focus guard.*

</div>

---

## Key Features

- **Macro Recorder with Simultaneous Keys (`W` + `Space`)**
  - Captures real `KeyDown`/`KeyUp` transitions using **Hardware Scan Codes** (`SendInput`), deduplicating Windows auto-repeat and indexing by physical key `(scan_code, extended)`.
  - **Source-level filters:** independently toggle **Keyboard**, **Clicks/Scroll**, and **Mouse Movement** (unchecked categories are never recorded).
  - **Incremental Live Feed:** inspect held keys and captured events in real time inside a virtualized timeline (`QTableView`) with a visual concurrency bar.
  - **Full keyboard-only editing:** swap keys, adjust start/duration (`ms`), add, reorder, batch-shift (`±ms`), delete all occurrences of a key, trim leading wait, and use `Ctrl+Z` / `Ctrl+Y`. Mouse events remain strictly **read-only**.
  - **Macro library (`.macker` / `.macker.json`):** save into `macros/`, organize with subfolders/categories, favorites (`★`), tags, and instant search; duplicate, rename, delete, **append recordings incrementally (`Continue (+)`)** in one Undo step, **simplify mouse paths (Ramer-Douglas-Peucker)**, open files via double-click or **Drag & Drop** (single-instance IPC), and reopen the last macro automatically on launch.
  - **Advanced Humanization (opt-in):** optional speed variance, key-hold/pause jitter, and smooth cubic Bézier curves for mouse jumps `> 40 px` (disabled by default for full determinism).

- **Complete, Ultra-Light Auto Clicker and Auto Key Presser**
  - Buttons **`Left`**, **`Middle`**, **`Right`**, **`X1 (Back)`**, and **`X2 (Forward)`**, **or Keyboard mode (Auto Key Presser)** in **`Single`**, **`Double`**, and **`Hold`** modes.
  - **Hold-to-Run mode:** trigger either the Auto Clicker/Key Presser or macro playback while holding a key or side button (`Mouse X1`/`Mouse X2`), with `GetAsyncKeyState` reconciliation and immediate Safety Release.
  - Hours/Minutes/Seconds/Milliseconds interval (enforced **`10 ms` / `~100 CPS`** safety floor with hover tooltip), **Jitter (`± ms`)**, **Click hold duration (`click_hold_ms`)**, and **Position jitter (`± px`)**.
  - Kernel-timed waiting without spin-waiting and batched `SendInput` dispatch when `click_hold_ms = 0` for minimal CPU usage.
  - **Multi-monitor fullscreen crosshair overlay** to capture `(X, Y)` coordinates without clicking through to the window underneath.
  - **Quick presets** configurable and saved automatically.

- **Contextual Picture-in-Picture (PiP) Mini Mode**
  - Collapses the main window into a draggable `Always-on-Top` mini panel tailored to the active tool (**Macro** or **Auto Clicker**), with a fast `Macro | Clicker` switch, configurable opacity with auto-fade, optional target-window refocus, and full state synchronization.

- **Safe Focus Mode, Safety Release, and Global Hotkeys**
  - Bind a target window (e.g., `Roblox`) to automatically pause with **immediate Safety Release** (releasing every held key/button) whenever the window loses focus (`Alt+Tab`), then resume and restore held inputs once focus returns.
  - **Composite global hotkeys** (`Ctrl+F1`, `Shift+Esc`, etc.), blank by default for free setup, with **conflict detection** and blocking of high-risk combinations (`Alt+F4`, `Ctrl+Alt+Del`, `Win`, etc.).
  - ***Stop on User Movement*:** configurable option to automatically **stop** or **pause** (with immediate Safety Release) upon detecting physical mouse movement or key presses during playback or Auto Clicker execution.

- **Experience, Security, and Customization**
  - **3-step Quick Guide** on first run (re-openable under **Settings → Quick Guide**) and **built-in update checker** with mandatory SHA-256 verification (pure Python stdlib, zero `Qt6Network.dll`).
  - **Multi-language (`PT-BR` / `EN-US`)**, **Per-Game/App Profiles** (atomic switching from the header or PiP), and **Command Palette (`Ctrl+K`)**.
  - **Visual Timeline Editor (*Piano Roll* / Gantt in `QPainter`)** with zoom, multi-drag, `10 ms` snap, one `Undo` step per drag, and read-only `MouseEvent` items.
  - **8 high-contrast native themes** (**Dark Graphite**, **Light**, **Midnight**, **Amethyst**, **Emerald**, **Rosé Pine**, **Obsidian Amber**, and **Arctic Nord**) + **Custom Theme Editor** with WCAG 2.1 contrast validation, `.json` Import/Export, synchronized native title bar (`dwmapi`), and responsive layout.

---

## Macker vs. Common Recorders

| Technical Criterion | Macker (`v3.6.0`) | Common Recorders |
| :--- | :---: | :---: |
| True simultaneous keys via Hardware Scan Codes | Yes (physical `KeyDown`/`KeyUp`) | Usually sequential or no scan codes |
| Editable visual timeline (Gantt / Piano Roll + `Undo`/`Redo`) | Yes (`10 ms` snap and multi-drag) | Rarely, or plain text list only |
| Safety Release on `Alt+Tab` / user movement | Yes (immediate + Safe Focus) | Rare (stuck-key risk) |
| `10 ms` Auto Clicker with Hold-to-Run and batched `SendInput` | Yes (`L/M/R/X1/X2` + keyboard) | Basic or no Hold-to-Run mode |
| Self-contained portable mode (`portable.flag`) | Yes (local `macros\` and `data\`) | Often scatters files across the OS |
| SHA-256 verification and built-in Updater (no `Qt6Network.dll`) | Yes (Python stdlib + `.sha256`) | Rarely available |
| Open-source GPL-3.0 with zero ads or telemetry | Yes (fully auditable on GitHub) | Often closed-source or adware |

---

## Windows Installation

Download the latest release from the [Releases page](https://github.com/brunogmanhaes-cell/Macker/releases/latest) or visit the **[Official Landing Page](https://brunogmanhaes-cell.github.io/Macker/)**:

### 0. Via `winget` (pending `microsoft/winget-pkgs` approval)

```powershell
winget install Macker.Macker
```

### 1. Native Installer (Recommended) — `Macker-Setup-v3.6.0-win64.exe` (+ `.sha256`)

- Installs per-user without requiring Administrator rights (`%LOCALAPPDATA%\Programs\Macker`), with an optional wizard toggle for all-users installation (`C:\Program Files\Macker`).
- Fast startup (internal `--onedir` layout), Start Menu/Desktop shortcuts, `.macker` double-click association, and an *"Open with Macker"* context menu entry for `.json` (without overriding your default editor).
- **Macro storage (Installed Mode):** `%APPDATA%\Macker\macros\` (accessible via the *"Open folder"* button in the **Macro** and **Settings** tabs), preserved across updates, UAC elevation, and uninstalls.

### 2. Portable Version — `Macker-Portable-v3.6.0-win64.zip` (+ `.sha256`)

- No installation required. Extract anywhere (including USB drives) and run `Macker.exe`.
- With `portable.flag` present, your macros (`macros\`), settings, and logs (`data\`) stay 100% self-contained inside the portable directory.

### SHA-256 Integrity Verification (PowerShell)

Download the installer (or portable ZIP) and its matching `.sha256` file into the same folder, then run:

```powershell
$file = "Macker-Setup-v3.6.0-win64.exe"
$expected = (Get-Content "$file.sha256").Split()[0].ToLower()
$actual = (Get-FileHash $file -Algorithm SHA256).Hash.ToLower()
if ($actual -eq $expected) { "SHA-256 OK: $actual" } else { throw "HASH MISMATCH: $actual != $expected" }
```

---

## Requirements

- Windows 10 or Windows 11 (64-bit)
- Python `3.11+` (only to run from source; the installer and portable build are self-contained)
- Inno Setup 6 (only to build `Macker-Setup-*.exe`: `winget install JRSoftware.InnoSetup`)

---

## Source Code and Tests

### Run from Source

```powershell
# 1. Create a virtual environment
python -m venv .venv

# 2. Install runtime and dev dependencies
.\.venv\Scripts\pip.exe install -e ".[dev]"

# 3. Launch Macker
.\.venv\Scripts\python.exe -m macker.main
```

### Run Tests and Static Checks

```powershell
.\.venv\Scripts\ruff.exe check src tests scripts
.\.venv\Scripts\mypy.exe src
.\.venv\Scripts\pytest.exe -v
```

### Build Installer, Portable ZIP, and Local Executable (`build_exe.ps1`)

```powershell
# Full release: Inno Setup Installer + Portable ZIP (+ .sha256)
.\build_exe.ps1 -ReleaseAll

# Installer only (dist\Macker-Setup-v3.6.0-win64.exe)
.\build_exe.ps1 -Installer

# Self-contained Portable ZIP only (dist\Macker-Portable-v3.6.0-win64.zip)
.\build_exe.ps1 -Portable

# Fast local build at app\Macker.exe preserving app\macros\
.\build_exe.ps1

# Local folder build (dist\Macker\Macker.exe)
.\build_exe.ps1 -OneDir

# Optimized Nuitka build (requires pip install nuitka)
.\build_exe.ps1 -Mode nuitka
```

---

## Real Benchmarks

Offline results reproducible locally via `.\.venv\Scripts\python.exe scripts\benchmark.py` (`NullInputBackend`, zero real `SendInput`):

- **OS:** Windows 11 (`10.0.26300`) — AMD64 (12 cores) — Python 3.15.0

| Scenario | Mode | Metric | Value |
| :--- | :--- | :--- | ---: |
| 10 ms Timer | `spin_window_s=0.0` (power-saving kernel) | jitter p50 / p95 / p99 | **0.32 / 0.56 / 0.62 ms** |
| 10 ms Timer | `spin_window_s=0.003` (hybrid sub-ms) | jitter p50 / p95 / p99 | **0.00 / 0.00 / 0.00 ms** |
| 10 ms Auto Clicker | `click_hold_ms=0` (batch) | effective CPS (100 clicks) | **98.3 CPS** (0.00% CPU) |
| 10 ms Auto Clicker | `click_hold_ms=10` | effective CPS (100 clicks) | **87.8 CPS** (0.00% CPU) |
| Scale (10,000 events) | `build_schedule()` | latency | **17.63 ms** |
| Scale (10,000 events) | `TimelineTableModel.set_items` | latency | **0.05 ms** |
| Scale (10,000 events) | `TimelineCanvasWidget.set_items + repaint` | latency | **10.37 ms** |

---

## Responsible Use and Governance

Macker operates exclusively in **user-mode** through the documented Windows `SendInput` API — it does not inject DLLs or read/modify memory in other processes. Always respect the Terms of Service and rules of any application or game you automate.

- **Release history:** [CHANGELOG.md](CHANGELOG.md)
- **Contributing guide:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Security policy and responsible disclosure:** [SECURITY.md](SECURITY.md)
- **WinGet publishing guide:** [docs/WINGET_PUBLISHING.md](docs/WINGET_PUBLISHING.md)
- **Microsoft Defender / SmartScreen false positives:** [docs/DEFENDER_SUBMISSION.md](docs/DEFENDER_SUBMISSION.md)

---

## License and Third-Party Notices

- This project is distributed under the **[GNU General Public License v3.0 (GPL-3.0)](LICENSE)** — free software provided **"AS IS"**, without warranty of any kind (see full terms in [LICENSE](LICENSE)).
- Third-party components bundled or used during builds (including **PySide6 / Qt 6**, **Python**, **PyInstaller**, and **Inno Setup 6**) are documented in **[THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt)**.
