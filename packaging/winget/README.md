# Macker WinGet Manifests

This directory documents the layout and generation workflow for the official
[WinGet](https://learn.microsoft.com/en-us/windows/package-manager/) (`microsoft/winget-pkgs`)
manifests for **`Macker.Macker`** (schema **`1.6.0`**).

## Directory Layout

Generated manifests follow the exact directory convention required by
`microsoft/winget-pkgs`:

```text
dist/winget/manifests/m/Macker/Macker/<version>/
├── Macker.Macker.yaml                # version (DefaultLocale: en-US)
├── Macker.Macker.installer.yaml      # installer (Inno Setup, user & machine x64)
├── Macker.Macker.locale.en-US.yaml   # defaultLocale (English - US)
└── Macker.Macker.locale.pt-BR.yaml   # locale (Portuguese - Brazil)
```

Manifests are intentionally generated into `dist/` (not committed with dummy
hashes) so they always reference the exact SHA-256 sidecar of a published
`Macker-Setup-v<version>-win64.exe` release asset.

## Generate & Validate

The generator (`scripts/generate_winget_manifests.py`) uses 100% Python
standard library (no `PyYAML` required):

```powershell
# Using the .sha256 sidecar created by build_exe.ps1
.\.venv\Scripts\python.exe scripts\generate_winget_manifests.py `
  --version 3.4.0 `
  --sha256-file dist\Macker-Setup-v3.4.0-win64.exe.sha256 `
  --validate

# Validate an already generated manifest directory
.\.venv\Scripts\python.exe scripts\generate_winget_manifests.py `
  --output-dir dist\winget\manifests\m\Macker\Macker\3.4.0 `
  --validate
```

## Key Metadata Sources

| Field | Value | Source |
| :--- | :--- | :--- |
| `PackageIdentifier` | `Macker.Macker` | WinGet convention |
| `ProductCode` | `{8F4C2A9E-7B31-4E6D-A512-9C7D1E4F8301}}_is1` | `AppId` in `installer/macker.iss` |
| `InstallerType` | `inno` | `installer/macker.iss` |
| `Scope` | `user` (`/CURRENTUSER`), `machine` (`/ALLUSERS`) | `PrivilegesRequired=lowest` + `dialog` |
| `License` | `GPL-3.0` | `LICENSE` |

For the complete free submission guide (including `winget validate`, local
installation testing, and opening a PR in `microsoft/winget-pkgs`), see
[docs/WINGET_PUBLISHING.md](../../docs/WINGET_PUBLISHING.md).
