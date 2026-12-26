"""The section of one version in CHANGELOG.md: the text of its GitHub release (release.yml).

    python scripts/release_notes.py 1.2.0 [output file]

spt-tui shows that text in its «What's new» window after an update, so a release without it shows
nothing. Exits with 1 when the version has no section. The format is in CONTRIBUTING.md.
"""
import pathlib
import re
import sys

CHANGELOG = pathlib.Path(__file__).resolve().parent.parent / "CHANGELOG.md"


def notes(version: str, text: str) -> str:
    """What is under ``## [vX.Y.Z] - date``, up to the next version ("" when there is none)."""
    m = re.search(rf"^## \[v?{re.escape(version)}\][^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def main(argv) -> int:
    if len(argv) not in (2, 3):
        print(__doc__)
        return 2
    body = notes(argv[1].lstrip("v"), CHANGELOG.read_text(encoding="utf-8"))
    if not body:
        print(f"CHANGELOG.md has no section «## [v{argv[1].lstrip('v')}] - YYYY-MM-DD»", file=sys.stderr)
        return 1
    if len(argv) == 3:
        pathlib.Path(argv[2]).write_text(body + "\n", encoding="utf-8")
    else:
        sys.stdout.buffer.write((body + "\n").encode())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
