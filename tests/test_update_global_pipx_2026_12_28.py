"""A `pipx install --global` cannot be updated with a plain `pipx upgrade` (2026-12-28).

Run standalone:  python tests/test_update_global_pipx_2026_12_28.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spt_tui.system import update_check as uc

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append(bool(cond))
    print(("PASS" if cond else "FAIL"), "-", name, f"  :: {detail}" if detail and not cond else "")


def detect(prefix):
    return uc.detect_install(frozen=False, prefix=prefix, root="/nowhere",
                             which=lambda n: "/usr/bin/pipx", isdir=lambda p: False)


os.environ.pop("PIPX_GLOBAL_HOME", None)
i = detect("/opt/pipx/venvs/spt-tui")
check("global: the command has sudo and --global", i.command == "sudo pipx upgrade --global spt-tui", i.command)
check("global: the app does not run it", not i.can_run and not i.argv)
i = detect("/home/u/.local/share/pipx/venvs/spt-tui")
check("per user: unchanged", i.command == "pipx upgrade spt-tui" and i.can_run, i.command)
os.environ["PIPX_GLOBAL_HOME"] = "/srv/pipx"
i = detect("/srv/pipx/venvs/spt-tui")
check("another PIPX_GLOBAL_HOME", i.command.startswith("sudo ") and not i.can_run, i.command)

print(f"{sum(RESULTS)}/{len(RESULTS)} checks passed")
sys.exit(0 if all(RESULTS) else 1)
