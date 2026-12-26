# Installer Setup

How the Windows installer for SPT-TUI is built, released, and rebuilt for new
versions. Everything here is about **distribution** — turning the source into a
one-click `spt-tui-setup-<version>.exe` that installs the app and `mpv`, with no
Python on the user's machine. `librespot`, `yt-dlp` and `ytmusicapi` are **not** in
it, on purpose: the user installs them after accepting a notice in the app.

If you just want to develop, ignore all of this and run `python -m spt_tui`.

> **Windows only.** Linux and macOS have no bundled installer — users install
> with `pipx install git+https://github.com/naarvent/spt-tui.git`.
> See the main `README.md`. This folder is entirely about the Windows `.exe`.

## The one thing to remember

**Releasing a new version is a single tag push.** Write the changelog, bump the
version, push `main`, push the tag — GitHub Actions builds the installer and attaches it to the release.

```
git tag v0.3.0
git push origin v0.3.0
```

Full steps in **[01 - Release a new version](01%20-%20Release%20a%20new%20version.md)**.

## What lives where

| File | Purpose |
| --- | --- |
| `.github/workflows/release.yml` | CI pipeline: takes the release text from the changelog, freezes the app, adds mpv, packages the installer, attaches it to the release. |
| `spt.spec` | PyInstaller config that freezes `spt_tui` into `dist/spt/spt.exe` (a folder with a bundled Python). |
| `installer/spt-tui.iss` | Inno Setup script: takes the frozen folder with `mpv.exe` and produces the installer. |
| `spt_tui/__init__.py` | Holds `__version__` — the single source of truth for the version. |
| `pyproject.toml` | Reads the version from `__init__.py` (hatchling dynamic) and defines the `spt` command. |

## The guides

1. **[Release a new version](01%20-%20Release%20a%20new%20version.md)** — the normal flow, start to finish.
2. **[Build the installer locally](02%20-%20Build%20the%20installer%20locally.md)** — make the `.exe` on your own Windows machine without CI (for testing).
3. **[How the pieces fit](03%20-%20How%20the%20pieces%20fit.md)** — reference: what each file does.
4. **[Troubleshooting and notes](04%20-%20Troubleshooting%20and%20notes.md)** — SmartScreen, signing, common build failures.
