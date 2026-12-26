# Build the installer locally

For testing the installer on your own Windows machine without going through CI.
The result is identical to what CI produces. CI is still the way to publish a
real release (reproducible, hashed, attached to the tag).

## One-time prerequisites

1. **Python** and, from the repo root, the app with **PyInstaller** (in a clean virtual environment: what is
   installed there can end up in the freeze):
   ```
   pip install ".[subsonic]" pyinstaller
   ```

2. **Inno Setup 6** — install it one of two ways, which land the compiler
   (`ISCC.exe`) in different places:
   - `winget install JRSoftware.InnoSetup` → `%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe`
   - the installer from https://jrsoftware.org/isdl.php → `C:\Program Files (x86)\Inno Setup 6\ISCC.exe`

   Use whichever path exists in the ISCC command in step 4. (CI uses `choco`,
   which lands it in `Program Files (x86)`.)

## Build steps

Run these from the repo root in PowerShell.

1. **Freeze the app:**
   ```powershell
   pyinstaller spt.spec --noconfirm
   ```
   This creates `dist\spt\` containing `spt.exe` and its dependencies.

2. **Copy mpv beside the app.** Use the build pinned as `MPV_TAG` in `.github/workflows/release.yml`
   (`shinchiro/mpv-winbuild-cmake`, the plain `mpv-x86_64-…7z`), unpacked:
   ```powershell
   Copy-Item mpv-extract\mpv.exe dist\spt\mpv.exe
   Get-ChildItem mpv-extract -Filter *.dll | Copy-Item -Destination dist\spt\
   ```

3. **Sanity-check the freeze:**
   ```powershell
   dist\spt\spt.exe --version
   ```
   It should print `spt-tui <version>`. You can also just run `dist\spt\spt.exe`
   to launch the full TUI and play something.

4. **Build the installer** (use your real version for `AppVersion`, and the ISCC
   path that matches how you installed Inno — see prerequisites):
   ```powershell
   # winget install:
   & "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" /DAppVersion=1.2.0 installer\spt-tui.iss
   # or classic installer:
   & "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" /DAppVersion=1.2.0 installer\spt-tui.iss
   ```
   The installer lands at `dist\installer\spt-tui-setup-1.2.0.exe`.

5. **Install it and test:** double-click the `.exe`, let it install, open a
   **new** terminal (so it picks up the updated `PATH`), and run `spt`.

## Notes

- Steps 1–4 are exactly what the CI workflow does; the only difference is CI also
  computes checksums and attaches the result to a release.
- If PyInstaller misses a module or data file and the app fails at runtime, add it
  to `spt.spec` — see [Troubleshooting](04%20-%20Troubleshooting%20and%20notes.md).
- The frozen `dist\spt\` folder is throwaway; delete `dist\` and `build\` to start
  clean.
