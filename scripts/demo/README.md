# Demo GIFs

Scripts that record the GIF at the top of the main README and the ones of the wiki's Demo page in a real terminal
(kitty), with the real app, on a demo library. Nothing personal and nothing with someone
else's rights ends up in them.

```bash
scripts/demo/make_all.sh            # every GIF
scripts/demo/record.sh demo         # one (the name of a file in scenes/): demo is the README's
```

## What is in the GIFs

- **Music**: none of anybody's. `make_library.py` synthesises the songs with ffmpeg
  (chords, kick and hi-hats from sine waves and noise) and tags them with invented artists,
  albums and titles. The lyrics are written for the demo. The GIFs have no sound anyway;
  the audio only feeds the visualizer.
- **Services**: none. The app runs on the *Local files* provider with that folder. No
  Spotify, YouTube Music or Navidrome account, so no covers, names or logos of theirs.
  The provider list (`providers.gif`) is shown, never used.
- **You**: nothing but your wallpaper (see below) and the look of your kitty. It runs `spt` directly, or, in
  `demo`, a bare shell whose prompt is only `$ `: no user or host. The library is in `/var/tmp/spt-tui-demo`, a
  path without your user name. The app runs
  with its own data folder, config, D-Bus, no keyring, no update check, no online lyrics.

Want real music instead? Only music you may share: CC0 / public domain, or Creative
Commons with attribution (then credit it under the GIF). Put the files in
`$DEMO_DIR/music/<Artist>/<Album>/` and the `.lrc` in `$DEMO_DIR/template/lyrics/`.

## How it records without touching your desktop

`record.sh` starts a private **headless sway** (its own Wayland socket, no window, your
compositor never sees it), opens **kitty** in it with your `kitty.conf`, sends the keys of
`scenes/<name>.scene` with **wtype**, films it with **wf-recorder** and converts it with
**ffmpeg** (1.5× speed, palette, 12 fps, 1920x1080; **gifsicle** squeezes it if installed). Audio goes to
a temporary silent PipeWire sink (`pactl`), removed at the end. Temporary files go to `/var/tmp`, not to `/tmp`,
which is often memory.

## The wallpaper

The terminal looks see-through over the wallpaper `awww` shows at that moment. kitty paints a blurred copy of it, with
the `background_opacity` of your `kitty.conf`, and ffmpeg puts the sharp one around the window.
`WALLPAPER=/some/picture.jpg` uses another one and `WALLPAPER=none` none. **Before publishing, make sure you may
publish that picture.**

Needs: `sway kitty wtype wf-recorder ffmpeg dbus mpv cava` (optional `gifsicle`, `pactl`).
Arch: `sudo pacman -S sway wf-recorder wtype ffmpeg mpv cava gifsicle grim`.

Settings by environment: `WIDTH`/`HEIGHT` (1920x1080), `FONT_SIZE` (15), `PADDING` (16), `FPS` (12), `SPEED` (1.5: the
GIF plays 1.5× faster than recorded), `HOLD` (2 s on the last frame), `GIF_WIDTH` (1920), `WALLPAPER`, `OPACITY`, `BLUR` (12), `GAP` (20: wallpaper
around the window), `ACCENT`, `KITTY_CONF`, `READY_WAIT` (5 s), `TYPE_DELAY` (70 ms), `KEEP_RAW=1` (keep the video),
`KEEP_RUN=1` (keep the logs), `DEMO_DIR`, `OUT_DIR`, `FORCE=1` (make_all: rebuild the library).

A scene can fix its own at the top, and they win over the environment:

```
#: START=shell SPEED=1.5 FPS=15
```

`START=shell` begins at the bare prompt, so the scene types `spt` itself.

## Scenes

One command per line, `#` for comments:

| Command | Does |
|---|---|
| `wait 1.5` | pause, in seconds |
| `key Down Return` | keys by xkb name (`Return Escape space Tab Up Down slash less question bracketleft`…) |
| `ctrl c` · `shift Up` · `alt x` | one key with a modifier |
| `type some text` | typed letter by letter |
| `times 3 key Down` | repeat a command |
| `shot ../screenshot.png` | a PNG of the screen (path relative to `OUT_DIR`; needs `grim`) |

The scenes were written from the key map without running them: on the first recording,
check each GIF and adjust the keys or the waits where a step lands somewhere else.

## After recording

Look at every GIF: a song must be playing (the time moves) and the lyrics and bars must move. The GIFs land in
`assets/demo/`, which git ignores: copy `demo.gif` to `assets/demo.gif`, which is the README's, and the others to
`images/` in the wiki's repository. GitHub shows big GIFs late: each one is 1 to 3 MB.

The `shot` pictures (`assets/*.png`) of `gallery`, `screenshot`, `lyrics-karaoke`, `visualizer` and `queue-devices`
are not in the README any more. With `OUT_DIR` they land in the folder above it.
