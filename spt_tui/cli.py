"""Commands that do not open the app: ``spt now | next | prev | toggle | doctor | theme | backup``.

The playback ones talk to the running app over MPRIS with ``playerctl`` (Linux), so they work with
every source and never sign in anywhere."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys

COMMANDS = ("now", "next", "prev", "toggle", "doctor", "theme", "backup")
PLAYERCTL = ["playerctl", "-p", "spt_tui"]
_CONTROL = {"next": "next", "prev": "previous", "toggle": "play-pause"}


def split_global_options(argv):
    """(options before the command, the command and its arguments). The second is
    empty when there is no command: the whole line is then for the app."""
    i = 0
    while i < len(argv) and argv[i].startswith("-"):
        i += 2 if argv[i] in ("-p", "--provider", "--log-level") else 1
    if i < len(argv) and argv[i] in COMMANDS:
        return list(argv[:i]), list(argv[i:])
    return list(argv), []


def _playerctl(*args, run=subprocess.run):
    return run([*PLAYERCTL, *args], capture_output=True, text=True, timeout=5)


def now(waybar: bool, *, run=subprocess.run) -> int:
    done = _playerctl("metadata", "--format", "{{status}}\t{{artist}}\t{{title}}", run=run)
    parts = (done.stdout or "").rstrip("\n").split("\t")
    if done.returncode != 0 or len(parts) != 3:
        if waybar:
            print(json.dumps({"text": "", "class": "stopped"}))     # an empty text hides the module
            return 0
        print("spt-tui is not playing anything")
        return 1
    status, artist, title = parts
    song = " - ".join(x for x in (artist, title) if x)
    if waybar:
        # Waybar reads the text as Pango markup.
        esc = song.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        print(json.dumps({"text": esc, "tooltip": esc, "class": status.lower()}))
    else:
        print(("▶ " if status == "Playing" else "⏸ ") + song)
    return 0


def control(command: str) -> int:
    done = _playerctl(_CONTROL[command])
    if done.returncode != 0:
        print("spt-tui is not running", file=sys.stderr)
    return done.returncode


def doctor() -> int:
    """What is installed and signed in. Reads only; prints no keys."""
    from . import __version__, config
    from .playback import soloist
    from .playback.local_player import LocalPlayer

    rows = [("spt-tui", __version__), ("python", sys.version.split()[0]), ("data folder", config.CACHE_DIR)]
    for tool in ("mpv", "yt-dlp", "cava", "playerctl"):
        rows.append((tool, shutil.which(tool) or "not found (optional)"))
    player = soloist.SoloistPlayer(None)
    path = player.binary_path()
    if path:
        left = player.days_left()
        rows.append(("soloist", f"{path}" + (f" ({left} days left)" if left is not None else "")))
        rows.append(("soloist key / paired", f"{'yes' if player.has_key() else 'no'} / "
                                             f"{'yes' if player.is_authenticated() else 'no'}"))
    else:
        rows.append(("soloist", "not installed (optional)"))
    libre = LocalPlayer(None)
    rows.append(("librespot", libre.binary_path() or "not found (optional)"))
    rows.append(("local player", soloist.chosen(config.CACHE_DIR)))
    rows.append(("Spotify app", "set" if config.CLIENT_ID else "no Client ID yet"))
    width = max(len(k) for k, _v in rows)
    for k, v in rows:
        print(f"{k.ljust(width)}  {v}")
    return 0


def theme(args) -> int:
    from .ui import theming
    if args[:1] == ["reset"]:
        theming.clear_custom()
        print("theme reset")
        return 0
    if len(args) == 2 and args[0] == "import":
        try:
            n = theming.import_custom(args[1])
        except (OSError, ValueError) as exc:
            print(f"not imported: {exc}", file=sys.stderr)
            return 1
        print(f"theme imported ({n} colours); restart spt")
        return 0
    print("usage: spt theme import FILE.json | spt theme reset", file=sys.stderr)
    return 2


def backup(args) -> int:
    """Your own playlists and liked songs to .json + .m3u8 (restore them with Library > Import Playlists)."""
    from .library import playlist_io as pio
    from .providers import create_provider
    provider, notice = create_provider()
    if notice:
        print(notice, file=sys.stderr)      # fell back to another source: not the backup asked for
        return 1
    spotify = getattr(provider, "name", "") == "spotify"
    if spotify and not provider.has_cached_token():
        print("sign in to Spotify in the app first", file=sys.stderr)
        return 1
    try:
        me = (provider.ensure().current_user() or {}).get("id") if spotify else None
    except Exception as exc:
        print(f"could not reach the account: {type(exc).__name__}", file=sys.stderr)
        return 1
    directory = args[0] if args else None
    offset, done, skipped, failed = 0, 0, 0, 0
    while True:
        try:
            page = provider.user_playlists(limit=50, offset=offset) or {}
        except Exception as exc:
            print(f"could not list the playlists: {type(exc).__name__}", file=sys.stderr)
            return 1
        items = page.get("items") or []
        for p in items:
            if not p or not p.get("id"):
                continue
            if spotify and (p.get("owner") or {}).get("id") != me:
                skipped += 1            # somebody else's: may not leave Spotify (Policy III.9)
                continue
            try:
                tracks = pio.fetch_playlist_tracks(provider, "playlist", p["id"])
                res = pio.export_playlist(p.get("name") or "playlist", tracks, provider.name, directory=directory, playlist_id=p["id"])
                print(f"{res['count']:5d}  {res['m3u']}")
                done += 1
            except Exception as exc:
                failed += 1
                print(f"failed: {p.get('name')}: {type(exc).__name__}", file=sys.stderr)
        offset += len(items)
        if not items or not page.get("next"):
            break
    liked = 0
    if getattr(getattr(provider, "capabilities", None), "can_like", True):
        try:
            tracks = pio.fetch_playlist_tracks(provider, "liked", None)
            if tracks:
                res = pio.export_playlist("Liked Songs", tracks, provider.name, directory=directory)
                print(f"{res['count']:5d}  {res['m3u']}")
                liked = res["count"]
        except Exception as exc:
            failed += 1
            print(f"failed: liked songs: {type(exc).__name__}", file=sys.stderr)
    print(f"{done} playlists saved" + (f", {liked} liked songs" if liked else "") + (f", {skipped} of other people left out" if skipped else ""))
    return 1 if failed else 0


def run_command(argv) -> int:
    command, rest = argv[0], list(argv[1:])
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")    # a redirected Windows console cannot encode every name
    try:
        if command == "now":
            return now("--waybar" in rest)
        if command in _CONTROL:
            return control(command)
    except FileNotFoundError:
        print("install playerctl to control spt from the terminal", file=sys.stderr)
        return 1
    except subprocess.TimeoutExpired:
        print("playerctl did not answer", file=sys.stderr)
        return 1
    if command == "doctor":
        return doctor()
    if command == "theme":
        return theme(rest)
    return backup(rest)
