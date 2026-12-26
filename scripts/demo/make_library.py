#!/usr/bin/env python3
"""Build the demo library used by the README GIFs: no real music, no real names.

Everything here is made up on purpose, so the GIFs carry no copyright or trademark
of anyone else:

* the audio is synthesised by ffmpeg (chords, a kick and hi-hats from sine waves and
  noise), so it is nobody's recording;
* artists, albums, titles and lyrics are invented for this demo;
* no Spotify, YouTube Music or Navidrome account is used: the app runs on the
  "Local files" provider with this folder.

Output (``--out``, default ``/var/tmp/spt-tui-demo``: a path without your user name)::

    music/<Artist>/<Album>/<NN> - <Title>.opus     tagged with mutagen
    template/spt_config.json                       provider "local", English UI
    template/lyrics/<artist> - <title>.lrc         enhanced LRC (word timing: karaoke)
    config/mpv/mpv.conf, config/cava/config        written by record.sh, not here

Run it with the repo's virtual environment (it needs ``mutagen``, a dependency of
spt-tui) and ffmpeg on PATH::

    .venv/bin/python scripts/demo/make_library.py [--out DIR] [--force]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

# --------------------------------------------------------------------- catalogue
# Invented names. If one ever turns out to be a real band, change it here.
CATALOGUE = [
    {"artist": "Velvet Static", "album": "Night Bus Sessions", "year": 2024, "bpm": 92, "key": 0, "songs": [
        "Orbit of Small Lights", "Paper Satellites", "Cold Coffee Sunrise", "The Last Tram Home",
        "Vending Machine Moon", "Empty Platform Waltz", "Windows at Four", "Hum of the Depot"]},
    {"artist": "Marigold Engines", "album": "Rust & Honey", "year": 2023, "bpm": 118, "key": 5, "songs": [
        "Copper Wires", "Slow Motion Summer", "Honey in the Gears"]},
    {"artist": "Low Orbit Choir", "album": "Signals", "year": 2025, "bpm": 128, "key": 7, "songs": [
        "Signal Lost", "Northern Antenna", "Quiet Orbit"]},
    {"artist": "Ana Brisa", "album": "Cartas al Mar", "year": 2022, "bpm": 84, "key": 3, "songs": [
        "Cartas al Mar", "Faro Encendido", "Marea Baja"]},
    {"artist": "Paper Lanterns Club", "album": "Rooftop Weather", "year": 2024, "bpm": 104, "key": 2, "songs": [
        "Rooftop Weather", "Half Past Neon", "Borrowed Umbrella", "Kites After Midnight"]},
    {"artist": "Glass Harbour", "album": "Slow Tides", "year": 2021, "bpm": 76, "key": 9, "songs": [
        "Slow Tides", "Lighthouse Radio", "Salt on the Window"]},
]

# Playlists and likes, so the app does not look empty: (artist, title) by title.
PLAYLISTS = {
    "Late Night Drive": ["Half Past Neon", "Orbit of Small Lights", "Lighthouse Radio", "Quiet Orbit", "Copper Wires",
                         "Kites After Midnight", "Cold Coffee Sunrise", "Faro Encendido", "Signal Lost",
                         "The Last Tram Home", "Slow Tides", "Honey in the Gears"],
    "Focus": ["Slow Tides", "Northern Antenna", "Paper Satellites", "Marea Baja", "Salt on the Window"],
    "Sunday Kitchen": ["Honey in the Gears", "Rooftop Weather", "Cartas al Mar", "Slow Motion Summer"],
    "Rainy Tuesday": ["Borrowed Umbrella", "Copper Wires", "Cold Coffee Sunrise"],
}
LIKED = ["Orbit of Small Lights", "Half Past Neon", "Quiet Orbit", "Copper Wires", "Slow Tides", "Cartas al Mar"]

# Original lyrics written for this demo (free to use with the GIFs).
LYRICS = {
    ("Velvet Static", "Orbit of Small Lights"): [
        "We were counting windows from the night bus",
        "Every light a planet we could visit",
        "You said the city hums a quiet chorus",
        "And I could almost hear it",
        "Orbit of small lights",
        "Turning slowly round the two of us",
        "Orbit of small lights",
        "Hold on till the morning comes",
    ],
    ("Marigold Engines", "Copper Wires"): [
        "Copper wires singing in the rain",
        "Every spark is calling out your name",
        "Turn the dial until the static fades",
        "We were made of radio waves",
        "Copper wires, copper wires",
        "Carry me across the miles",
    ],
    ("Low Orbit Choir", "Signal Lost"): [
        "Signal lost above the clouds",
        "Only noise and empty sounds",
        "Find the frequency again",
        "Bring me back to where we began",
    ],
    ("Ana Brisa", "Cartas al Mar"): [
        "Escribo cartas para el mar",
        "Que nunca sabe contestar",
        "Las olas guardan cada voz",
        "Y la devuelven al sol",
    ],
}

SEMITONES = [0, 5, 7, 3]          # chord roots, every two bars (I - IV - V - bIII)
DURATION_S = 150                  # each song; long enough to scrub and read lyrics
FIRST_LINE_S = 6.0                # lyrics start
LINE_EVERY_S = 4.0


def die(msg: str) -> None:
    print(f"make_library: {msg}", file=sys.stderr)
    sys.exit(1)


def expr_for(bpm: int, key: int) -> str:
    """An ffmpeg aevalsrc expression: a chord that changes every two bars, a kick on the
    beat and hi-hats off the beat, so the visualizer has something to show."""
    beat = 60.0 / bpm
    bars2 = beat * 8
    step = "+".join(f"{s}*eq(mod(floor(t/{bars2:.4f}),4),{i})" for i, s in enumerate(SEMITONES))
    root = f"(110*pow(2,({key}+{step})/12))"
    pulse = f"(0.55+0.45*exp(-3*mod(t,{beat:.4f})))"
    chord = (f"{pulse}*(0.22*sin(2*PI*{root}*t)+0.16*sin(2*PI*{root}*1.2599*t)"
             f"+0.14*sin(2*PI*{root}*1.4983*t)+0.10*sin(2*PI*{root}*2*t))")
    kick = f"0.55*sin(2*PI*(48+60*exp(-25*mod(t,{beat:.4f})))*t)*exp(-9*mod(t,{beat:.4f}))"
    # An arpeggio of eighth notes with harmonics up to about 9 kHz, and a snare: without them
    # only a few bars on the left of the visualizer would move.
    half = beat / 2
    note = "+".join(f"{r}*eq(mod(floor(t/{half:.4f}),8),{i})" for i, r in enumerate((4, 5.04, 6, 8, 10.08, 8, 6, 12)))
    lead = "+".join(f"{0.13 / h ** 0.35:.3f}*sin(2*PI*{h}*{root}*({note})*t)*exp(-{2 + h * 0.5:.1f}*mod(t,{half:.4f}))"
                    for h in (1, 2, 3, 4, 6, 8))
    snare = f"0.30*(2*random(1)-1)*exp(-14*mod(t+{beat:.4f},{beat * 2:.4f}))"
    hat = f"0.16*(2*random(0)-1)*exp(-45*mod(t+{beat / 2:.4f},{beat:.4f}))"
    fade = f"min(1,t/2)*min(1,({DURATION_S}-t)/3)"
    return f"0.6*({chord}+{kick}+{lead}+{snare}+{hat})*{fade}"


def synth(path: str, bpm: int, key: int) -> None:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-f", "lavfi", "-i", f"aevalsrc='{expr_for(bpm, key)}':s=44100:d={DURATION_S}",
           "-ac", "2", "-c:a", "libopus", "-b:a", "64k", path]
    subprocess.run(cmd, check=True)


def make_song(path: str, bpm: int, key: int, tags: tuple) -> None:
    synth(path, bpm, key)
    tag(path, *tags)


def tag(path: str, artist: str, album: str, title: str, n: int, total: int, year: int) -> None:
    from mutagen.oggopus import OggOpus
    f = OggOpus(path)
    f["title"], f["artist"], f["album"], f["albumartist"] = title, artist, album, artist
    f["tracknumber"], f["tracktotal"], f["date"] = str(n), str(total), str(year)
    f["genre"] = "Demo"
    f["comment"] = "Synthesised for the spt-tui demo. No real recording."
    f.save()


def lrc_stamp(sec: float) -> str:
    m, s = divmod(max(0.0, sec), 60)
    return f"{int(m):02d}:{s:05.2f}"


def enhanced_lrc(lines: list[str], artist: str, title: str) -> str:
    """[mm:ss.xx]<mm:ss.xx> word <mm:ss.xx> word ... : real word timing for karaoke (k)."""
    out = [f"[ar:{artist}]", f"[ti:{title}]", "[by:spt-tui demo]"]
    t = FIRST_LINE_S
    for _round in range(3):                       # the song is long: sing it three times
        for line in lines:
            words = line.split()
            per = (LINE_EVERY_S * 0.85) / max(1, len(words))
            parts = [f"<{lrc_stamp(t + i * per)}> {w} " for i, w in enumerate(words)]
            out.append(f"[{lrc_stamp(t)}]" + "".join(parts) + f"<{lrc_stamp(t + LINE_EVERY_S * 0.9)}>")
            t += LINE_EVERY_S
        out.append(f"[{lrc_stamp(t)}]")            # instrumental gap
        t += LINE_EVERY_S * 2
        if t > DURATION_S - LINE_EVERY_S * len(lines):
            break
    return "\n".join(out) + "\n"


def lyrics_stem(artist: str, title: str) -> str:
    """Same rule as the app (LyricsMixin._lyrics_file_stem on "<Artist> - <Title>")."""
    import re
    return re.sub(r'[\\/:*?"<>|]+', "_", f"{artist} - {title}".strip()).lower()


def fill_library(tmpl: str, music: str) -> None:
    """The playlists and likes, written by the app's own code into the template's data folder."""
    os.environ["SPT_TUI_CACHE_DIR"] = tmpl           # before importing spt_tui: never the real library
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from spt_tui.providers.local_files import LocalFilesProvider
    prov = LocalFilesProvider(dirs=[music])
    prov.rescan()
    by_title = {t["name"]: t for t in prov._tracks.values()}
    for name, titles in PLAYLISTS.items():
        pl = prov.library.create_playlist(name)
        prov.library.add_tracks(pl["id"], [by_title[t] for t in titles])
    prov.library.add("tracks", [by_title[t] for t in LIKED])
    fill_history(tmpl, list(by_title.values()))


def fill_history(tmpl: str, tracks: list) -> None:
    """Three invented weeks of listening, for the stats view."""
    from spt_tui.library.history import HISTORY_FILE, HistoryStore, record_for
    path = os.path.join(tmpl, HISTORY_FILE)
    if os.path.exists(path):
        os.remove(path)
    rnd, now, plays = random.Random(7), int(time.time()), []
    weights = [1 + 14 // (n + 1) for n in range(len(tracks))]
    for day in range(21):
        for track in rnd.choices(tracks, weights, k=rnd.randint(4, 18)):
            plays.append(dict(record_for(track, "local"), ts=now - day * 86400 - rnd.randint(600, 40000)))
    HistoryStore(path).append(sorted(plays, key=lambda e: e["ts"]))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=os.environ.get("DEMO_DIR") or "/var/tmp/spt-tui-demo")
    ap.add_argument("--force", action="store_true", help="rebuild even if it exists")
    a = ap.parse_args()

    if not shutil.which("ffmpeg"):
        die("ffmpeg not found (Arch: sudo pacman -S ffmpeg)")
    try:
        import mutagen  # noqa: F401
    except ImportError:
        die("mutagen not found: run it with the repo's .venv/bin/python")

    music = os.path.join(a.out, "music")
    tmpl = os.path.join(a.out, "template")
    if os.path.isdir(music) and not a.force:
        print(f"demo library already at {a.out} (use --force to rebuild)")
        return
    shutil.rmtree(music, ignore_errors=True)
    shutil.rmtree(tmpl, ignore_errors=True)
    os.makedirs(os.path.join(tmpl, "lyrics"), exist_ok=True)

    pool, jobs = ThreadPoolExecutor(os.cpu_count() or 2), []
    for alb in CATALOGUE:
        folder = os.path.join(music, alb["artist"], alb["album"])
        os.makedirs(folder, exist_ok=True)
        total = len(alb["songs"])
        for n, title in enumerate(alb["songs"], 1):
            safe = title.replace("/", "-")
            path = os.path.join(folder, f"{n:02d} - {safe}.opus")
            print(f"  synth {alb['artist']} - {title}")
            jobs.append(pool.submit(make_song, path, alb["bpm"] + n * 3, alb["key"] + n,
                                    (alb["artist"], alb["album"], title, n, total, alb["year"])))
            words = LYRICS.get((alb["artist"], title))
            if words:
                with open(os.path.join(tmpl, "lyrics", lyrics_stem(alb["artist"], title) + ".lrc"),
                          "w", encoding="utf-8") as fh:
                    fh.write(enhanced_lrc(words, alb["artist"], title))

    for job in jobs:
        job.result()
    pool.shutdown()

    cfg = {
        "config_version": 3,
        "provider": "local",
        "language": "en",
        "music_dirs": [music],
        "history": True,
    }
    with open(os.path.join(tmpl, "spt_config.json"), "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
    fill_library(tmpl, music)
    print(f"demo library ready: {a.out}")


if __name__ == "__main__":
    main()
