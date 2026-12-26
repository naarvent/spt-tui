# Release a new version

CI does all the building: write the changelog, bump the version, push a tag.

## Steps

1. **Changelog.** In `CHANGELOG.md`, turn `## [Unreleased]` into `## [vX.Y.Z] - YYYY-MM-DD` and put a new empty
   `## [Unreleased]` above it. The format is in [CONTRIBUTING.md](../CONTRIBUTING.md#changelog). See what will be
   published with:

   ```
   python scripts/release_notes.py X.Y.Z
   ```

2. **Version.** Change `__version__` in `spt_tui/__init__.py`. It is the only place: `pyproject.toml`, the
   installer's name and `spt --version` read it from there.

3. **Check:** `python tests/run_all.py`, `ruff check .` and `mypy spt_tui`.

4. **Commit and push to `main`, and wait for its CI to be green.** `main` first, always: pipx and pip update
   from the default branch, not from the tag. A tag whose commit is not in `main` offers people an update that
   installs the old version again.

5. **Tag and push the tag:**

   ```
   git tag vX.Y.Z
   git push origin vX.Y.Z
   ```

6. **Wait for "Build Windows installer"** in the Actions tab. When it is green the GitHub release exists, with the
   changelog section as its text, the installer and `checksums.txt`. Apps out there find it within a day.

The build stops, on purpose, if the tag is not the version in `__init__.py` or if the changelog has no section for it.

## How people update

| Installed with | What happens |
| --- | --- |
| pipx / pip | **Update now** in the app, or `pipx upgrade spt-tui` |
| Windows installer | The app opens the release page; the new installer goes over the old one (same `AppId`): `PATH`, shortcuts and data stay |
| git checkout | The app shows the command |
| pipx, from 1.0 | Once by hand: `pipx uninstall spotify-tui`, then install `spt-tui` (the package changed its name) |

The next start shows *What's new* with the text of the release.

## Never change

- `AppId` in `installer/spt-tui.iss`: with another one Windows would install a second copy.
- The package name (`spt-tui`) in `pyproject.toml`: pipx cannot follow a rename.
- The `vX.Y.Z` form of the tag: the update check looks for it.

## Testing a build without releasing

**Run workflow** in the Actions tab builds the same installer and leaves it as an artifact of the run, without
touching any release.
