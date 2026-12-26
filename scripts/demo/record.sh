#!/usr/bin/env bash
# Record one README GIF: scripts/demo/record.sh <scene> [more scenes...]
#
# How it works (nothing touches your desktop session):
#   1. A private, invisible Wayland compositor: sway on the "headless" backend, with its
#      own socket. Your compositor (Hyprland, GNOME...) never sees a new output, your
#      focus and workspaces do not move.
#   2. kitty opens inside it with YOUR kitty.conf (theme, font), running spt directly:
#      no shell, so no prompt with your user or host name ends up in the GIF.
#   3. spt runs offline (an unreachable proxy: no online lyrics of real songs can show up)
#      on the demo library (scripts/demo/make_library.py: synthesised audio,
#      invented names) with its own data folder, config, mpv and cava settings, a
#      private D-Bus (MPRIS) and no keyring, update check or online lyrics.
#   4. Audio goes to a temporary silent PipeWire sink, so you hear nothing but the
#      visualizer still gets the signal. It is removed at the end.
#   5. wf-recorder films the headless screen while wtype plays the keys written in
#      scripts/demo/scenes/<scene>.scene; ffmpeg turns it into assets/demo/<scene>.gif.
#
# Needs: sway, kitty, wtype, wf-recorder, ffmpeg, dbus-run-session, mpv, cava (visualizer);
#        optional: pactl (silent sink), gifsicle (smaller GIFs), grim (the `shot` command).
# Arch:  sudo pacman -S sway wf-recorder wtype ffmpeg mpv cava gifsicle grim
#
# A scene can start with its own settings, which win over the environment:
#   #: SPEED=1 FPS=10 HEIGHT=900
#   #: START=shell     start at a bare "$ " prompt and let the scene type `spt`
#
# Settings (environment):
#   DEMO_DIR      demo library        (default /var/tmp/spt-tui-demo: outside your home, so
#                                      no screen of the app can show your user name)
#   ACCENT        accent colour of the app, e.g. '#b388ff' (default: its own)
#   OUT_DIR       where the GIFs go   (default <repo>/assets/demo)
#   WIDTH HEIGHT  screen in pixels    (default 1920 x 1080)
#   WALLPAPER     picture behind the terminal (default: the one awww shows now; none = no picture).
#                 It is seen blurred through kitty, as much as background_opacity in your
#                 kitty.conf lets through, and sharp around the window
#   OPACITY       0 to 1, instead of the background_opacity of kitty.conf
#   BLUR          blur of the wallpaper behind the terminal (default 12; 0 = none)
#   GAP           wallpaper around the window, in pixels (default 20)
#   FONT_SIZE     kitty font size     (default 15)
#   PADDING       space around the terminal's text (default 16)
#   FPS           GIF frames/second   (default 12)
#   SPEED         playback speed of the GIF (default 1.5: smoother, shorter; 1 = real time)
#   HOLD          seconds the last frame stays before the GIF starts again (default 2)
#   GIF_WIDTH     GIF width in px     (default 1920)
#   KITTY_CONF    another kitty.conf  (default: yours)
#   READY_WAIT    seconds before recording starts, while spt loads (default 5)
#   TYPE_DELAY    ms between typed letters (default 70)
#   KEEP_RAW=1    keep the .mkv next to the GIF
#   KEEP_RUN=1    keep the temporary folder (logs of sway, kitty, wf-recorder)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
DEMO_DIR="${DEMO_DIR:-/var/tmp/spt-tui-demo}"
OUT_DIR="${OUT_DIR:-$REPO/assets/demo}"
WIDTH="${WIDTH:-1920}"; HEIGHT="${HEIGHT:-1080}"
FONT_SIZE="${FONT_SIZE:-15}"; FPS="${FPS:-12}"; GIF_WIDTH="${GIF_WIDTH:-1920}"; SPEED="${SPEED:-1.5}"
HOLD="${HOLD:-2}"
PADDING="${PADDING:-16}"; START="${START:-app}"
READY_WAIT="${READY_WAIT:-5}"; TYPE_DELAY="${TYPE_DELAY:-70}"
PY="$REPO/.venv/bin/python"
SINK="spt_demo_sink_$$"          # its own, so several scenes can be recorded at once

die() { echo "record.sh: $*" >&2; exit 1; }
[ $# -ge 1 ] || die "usage: record.sh <scene> [scene...]   (scenes: $(ls "$HERE/scenes" | sed 's/\.scene$//' | tr '\n' ' '))"

for c in sway kitty wtype wf-recorder ffmpeg dbus-run-session mpv; do
    command -v "$c" >/dev/null || die "$c not found (Arch: sudo pacman -S sway kitty wtype wf-recorder ffmpeg dbus mpv)"
done
[ -x "$PY" ] || die "no $PY: create the venv first (python -m venv .venv && .venv/bin/python -m pip install -e .)"
[ -d "$DEMO_DIR/music" ] || "$PY" "$HERE/make_library.py" --out "$DEMO_DIR"

RUN="$(mktemp -d "${TMPDIR:-/var/tmp}/spt-demo.XXXXXX")"      # not /tmp: often memory, lost in a power cut
SWAY_PID=""; REC_PID=""; KITTY_PID=""; SINK_MODULE=""

cleanup() {
    [ -n "$REC_PID" ] && kill -TERM "$REC_PID" 2>/dev/null || true
    [ -n "$KITTY_PID" ] && kill "$KITTY_PID" 2>/dev/null || true
    [ -n "$SWAY_PID" ] && kill "$SWAY_PID" 2>/dev/null || true
    [ -n "$SINK_MODULE" ] && pactl unload-module "$SINK_MODULE" 2>/dev/null || true
    if [ "${KEEP_RUN:-0}" = 1 ]; then echo "record.sh: logs kept in $RUN" >&2; else rm -rf "$RUN"; fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# ------------------------------------------------------------------ silent audio sink
CAVA_SOURCE=""
if command -v pactl >/dev/null; then
    SINK_MODULE="$(pactl load-module module-null-sink sink_name=$SINK \
        sink_properties=device.description=spt-tui-demo 2>/dev/null || true)"
    [ -n "$SINK_MODULE" ] && CAVA_SOURCE="$SINK.monitor"
fi
mkdir -p "$RUN/config/mpv" "$RUN/config/cava"
if [ -n "$CAVA_SOURCE" ]; then
    printf 'audio-device=pulse/%s\nvolume=80\n' "$SINK" > "$RUN/config/mpv/mpv.conf"
    printf '[input]\nmethod = pulse\nsource = %s\n' "$CAVA_SOURCE" > "$RUN/config/cava/config"
else
    echo "record.sh: no pactl: audio muted, the visualizer will stay flat" >&2
    printf 'mute=yes\n' > "$RUN/config/mpv/mpv.conf"
    : > "$RUN/config/cava/config"
fi

# ------------------------------------------------------------------ wallpaper
# The compositor records the terminal alone. kitty paints the blurred wallpaper itself
# (background_image + background_tint), which looks like a see-through terminal, and ffmpeg
# puts the sharp one, with a round-cornered hole for the window, around it.
BLUR="${BLUR:-12}"; GAP="${GAP:-20}"
WALLPAPER="${WALLPAPER-$(awww query 2>/dev/null | sed -n 's/.*image: //p' | head -1)}"
[ "$WALLPAPER" = none ] && WALLPAPER=""
[ -z "$WALLPAPER" ] || [ -f "$WALLPAPER" ] || die "no wallpaper $WALLPAPER"
OPACITY="${OPACITY:-$(sed -n 's/^background_opacity  *//p' "${KITTY_CONF:-${XDG_CONFIG_HOME:-$HOME/.config}/kitty/kitty.conf}" 2>/dev/null | tail -1)}"
OPACITY="${OPACITY:-0.8}"
paint_wallpaper() {         # WIN_W x WIN_H: the window; back.png (behind it), frame.png (around it)
    WIN_W=$WIDTH; WIN_H=$HEIGHT
    [ -n "$WALLPAPER" ] || return 0
    WIN_W=$((WIDTH - 2 * GAP)); WIN_H=$((HEIGHT - 2 * GAP))
    ffmpeg -hide_banner -loglevel error -y -i "$WALLPAPER" -frames:v 1 -map_metadata -1 \
        -vf "scale=$WIDTH:$HEIGHT:force_original_aspect_ratio=increase,crop=$WIDTH:$HEIGHT,format=rgb24" "$RUN/wall.png"
    ffmpeg -hide_banner -loglevel error -y -i "$RUN/wall.png" -frames:v 1 \
        -vf "gblur=sigma=$BLUR,crop=$WIN_W:$WIN_H:$GAP:$GAP,format=rgb24" "$RUN/back.png"
    local r=10 dx dy
    dx="max(max($r-X,X-(W-1-$r)),0)"; dy="max(max($r-Y,Y-(H-1-$r)),0)"
    ffmpeg -hide_banner -loglevel error -y -f lavfi -i "color=white:s=${WIN_W}x$WIN_H,format=gray" -frames:v 1 \
        -vf "geq=lum='255*clip($r+0.5-hypot($dx,$dy),0,1)',pad=$WIDTH:$HEIGHT:$GAP:$GAP:black,negate" "$RUN/hole.png"
    ffmpeg -hide_banner -loglevel error -y -i "$RUN/wall.png" -i "$RUN/hole.png" -frames:v 1 \
        -filter_complex "[1]format=gray[m];[0][m]alphamerge,format=rgba" "$RUN/frame.png"
}

# ------------------------------------------------------------------ headless sway
start_sway() {
    cat > "$RUN/sway.conf" <<EOF
xwayland disable
output HEADLESS-1 resolution ${WIN_W}x${WIN_H} position 0 0
default_border none
default_floating_border none
gaps inner 0
seat * hide_cursor 1
focus_follows_mouse no
for_window [app_id="spt-demo"] focus
exec sh -c 'printf %s "\$WAYLAND_DISPLAY" > "$RUN/nest"'
EOF
    NEST=""; rm -f "$RUN/nest"
    # A copy under another name: some desktops kill any process called "sway" on sight
    # (seen 2026-12-03: SIGKILL within a second); the copy is the same program.
    cp "$(command -v sway)" "$RUN/spt-demo-compositor"
    WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman WLR_HEADLESS_OUTPUTS=1 \
        "$RUN/spt-demo-compositor" -c "$RUN/sway.conf" >"$RUN/sway.log" 2>&1 &
    SWAY_PID=$!
    # Its socket name, written by the config's exec line (a leftover socket of an earlier
    # run may be reused, so "the new file in XDG_RUNTIME_DIR" is not reliable).
    for _ in $(seq 50); do
        sleep 0.1
        NEST="$(cat "$RUN/nest" 2>/dev/null || true)"
        [ -n "$NEST" ] && break
        kill -0 "$SWAY_PID" 2>/dev/null || break
    done
    [ -n "${NEST:-}" ] || { tail -20 "$RUN/sway.log" >&2; die "headless sway did not start"; }
}

# ------------------------------------------------------------------ scene player
# Scene language, one command per line (# comments):
#   wait 1.5            pause (seconds)
#   key Down [Down...]  key names as xkb keysyms: Return Escape space Tab Up Down Left Right
#                       BackSpace Delete Home End Page_Up Page_Down F1 less question slash ...
#   ctrl c | shift Up | alt x      a key with a modifier
#   type some text      typed letter by letter (TYPE_DELAY ms each)
#   times 3 key Down    repeat one command
#   shot ../screenshot.png   a PNG of the screen right now (path relative to OUT_DIR; needs grim)
# Every wtype call uploads its own keymap; the client drops what comes right after it,
# so each call waits 200 ms first (seen 2026-12-03: the first key of each call was lost).
# Keys go through kitty's own remote control (wtype lost or changed Returns on 2026-12-03).
kkey() {
    local k; case "$1" in
        Return) k=enter ;; Escape) k=escape ;; Down) k=down ;; Up) k=up ;; Left) k=left ;; Right) k=right ;;
        Tab) k=tab ;; space) k=space ;; slash) k=slash ;;
        bracketleft|bracketright|less|question|greater)
            local ch; case "$1" in bracketleft) ch='[' ;; bracketright) ch=']' ;; less) ch='<' ;; question) ch='?' ;; greater) ch='>' ;; esac
            kitty @ --to "unix:$(ls "$RUN"/kitty.sock* 2>/dev/null | head -1)" send-text -- "$ch" </dev/null 2>>"$RUN/kkey.log" && return 0
            k="$1" ;;
        [A-Z]) kitty @ --to "unix:$(ls "$RUN"/kitty.sock* 2>/dev/null | head -1)" send-text -- "$1" </dev/null 2>>"$RUN/kkey.log" && return 0
               k="$1" ;;
        *) k="$1" ;;
    esac
    kitty @ --to "unix:$(ls "$RUN"/kitty.sock* 2>/dev/null | head -1)" send-key "$k" </dev/null 2>>"$RUN/kkey.log" || nwtype -k "$1"
}
nwtype() { WAYLAND_DISPLAY="$NEST" wtype -s 200 "$@" </dev/null; }
run_cmd() {
    local cmd="$1"; shift
    case "$cmd" in
        wait)  sleep "$1" ;;
        key)   for k in "$@"; do kkey "$k"; sleep 0.12; done ;;
        ctrl|shift|alt) nwtype -M "$cmd" -k "$1" -m "$cmd"; sleep 0.12 ;;
        type)  nwtype -d "$TYPE_DELAY" "$*"; sleep 0.1 ;;
        times) local n="$1"; shift; for _ in $(seq "$n"); do run_cmd "$@"; done ;;
        shot)  command -v grim >/dev/null || die "grim not found (sudo pacman -S grim)"
               mkdir -p "$(dirname "$OUT_DIR/$1")"
               WAYLAND_DISPLAY="$NEST" grim -o HEADLESS-1 "$RUN/shot.png" </dev/null
               if [ -n "$WALLPAPER" ]; then
                   ffmpeg -hide_banner -loglevel error -y -i "$RUN/shot.png" -i "$RUN/frame.png" \
                       -filter_complex "$ON_WALL" -frames:v 1 -pix_fmt rgb24 "$OUT_DIR/$1" </dev/null
               else cp "$RUN/shot.png" "$OUT_DIR/$1"; fi
               echo "  $OUT_DIR/$1" ;;
        *) die "unknown scene command: $cmd" ;;
    esac
}
play_scene() {
    local line
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%%#*}"; line="$(echo "$line" | sed 's/[[:space:]]*$//')"
        [ -z "$line" ] && continue
        # shellcheck disable=SC2086
        run_cmd $line
    done < "$1"
}

stop_recorder() {
    local i
    for i in 1 2 3; do
        kill -TERM "$REC_PID" 2>/dev/null || break
        for _ in $(seq 30); do kill -0 "$REC_PID" 2>/dev/null || break 2; sleep 0.1; done
    done
    kill -KILL "$REC_PID" 2>/dev/null || true
    wait "$REC_PID" 2>/dev/null || true
    REC_PID=""
}

# ------------------------------------------------------------------ one GIF
scene_settings() {          # the "#: KEY=value ..." lines at the top of a scene
    local pair
    for pair in $(sed -n 's/^#: *//p' "$1"); do
        case "$pair" in
            WIDTH=*|HEIGHT=*|FONT_SIZE=*|PADDING=*|FPS=*|SPEED=*|GIF_WIDTH=*|READY_WAIT=*|TYPE_DELAY=*|START=*)
                printf -v "${pair%%=*}" '%s' "${pair#*=}" ;;
            *) die "unknown setting in $1: $pair" ;;
        esac
    done
}

record_scene() {
    local scene="$1" file="$HERE/scenes/$1.scene"
    [ -f "$file" ] || die "no scene $file"
    local WIDTH="$WIDTH" HEIGHT="$HEIGHT" FONT_SIZE="$FONT_SIZE" PADDING="$PADDING" FPS="$FPS" SPEED="$SPEED"
    local GIF_WIDTH="$GIF_WIDTH" READY_WAIT="$READY_WAIT" TYPE_DELAY="$TYPE_DELAY" START="$START"
    scene_settings "$file"
    # What kitty runs: the app itself, or a bash without your files, history or prompt
    # (no user or host name on screen) where `spt` is the one of this repo.
    local run=("$PY" -m spt_tui)
    [ "$START" = shell ] && run=(HISTFILE=/dev/null PS1='$ ' PATH="$REPO/.venv/bin:$PATH" bash --noprofile --norc -i)
    local data="$RUN/data-$scene"
    rm -rf "$data"; cp -r "$DEMO_DIR/template" "$data"
    if [ -n "${ACCENT:-}" ]; then
        sed -i "s/^{/{\n  \"accent_color\": \"$ACCENT\",/" "$data/spt_config.json"
    fi
    local kconf=()
    [ -n "${KITTY_CONF:-}" ] && kconf=(--config "$KITTY_CONF")

    paint_wallpaper
    # The film is the main input, the wallpaper with a hole in it goes on top. The other way
    # round (the film over a one-frame picture) ffmpeg never saw the end: it kept inventing
    # frames until it had taken all the memory (seen 2026-12-26).
    ON_WALL="[0]format=gbrp,pad=$WIDTH:$HEIGHT:$GAP:$GAP[t];[t][1]overlay=0:0:format=gbrp"
    local see_through=()
    [ -n "$WALLPAPER" ] && see_through=(-o background_opacity=1 -o background_image="$RUN/back.png"
        -o background_image_layout=scaled -o background_tint="$OPACITY" -o background_tint_gaps=1)
    start_sway
    # spt with its own world: data, config (mpv, cava), D-Bus, no keyring, no network checks.
    WAYLAND_DISPLAY="$NEST" kitty "${kconf[@]}" --class spt-demo \
        -o font_size="$FONT_SIZE" -o confirm_os_window_close=0 -o remember_window_size=no \
        -o enable_audio_bell=no -o cursor_blink_interval=0 -o window_padding_width="$PADDING" "${see_through[@]}" \
        -o allow_remote_control=socket-only --listen-on "unix:$RUN/kitty.sock" \
        dbus-run-session -- env \
            SPT_TUI_CACHE_DIR="$data" XDG_CONFIG_HOME="$RUN/config" \
            SPT_MUSIC_DIR="$DEMO_DIR/music" SPT_KEYRING=off SPT_UPDATE_CHECK=off \
            SPT_SPICY_LYRICS=off SPT_LOCAL_PLAYER=0 SPT_OPEN_COMMAND=true SPT_IMAGES=1 SPT_LOG_LEVEL="${SPT_LOG_LEVEL:-INFO}" \
            SPOTIPY_CLIENT_ID= SPOTIPY_CLIENT_SECRET= \
            http_proxy=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9 \
            HTTP_PROXY=http://127.0.0.1:9 HTTPS_PROXY=http://127.0.0.1:9 no_proxy= NO_PROXY= \
            "${run[@]}" >"$RUN/kitty-$scene.log" 2>&1 &
    KITTY_PID=$!
    sleep "$READY_WAIT"

    local raw="$RUN/$scene.mkv"
    WAYLAND_DISPLAY="$NEST" wf-recorder -o HEADLESS-1 -r 30 -c libx264rgb -p crf=0 -p preset=ultrafast -f "$raw" >"$RUN/rec.log" 2>&1 &
    REC_PID=$!
    sleep 1
    play_scene "$file"
    sleep 1
    # SIGTERM, not SIGINT: a background job of a script ignores SIGINT, so wf-recorder never
    # stopped (seen 2026-12-03). It finishes the file on SIGTERM too.
    # It may also wait for one more frame that a still screen never sends: ask again, then kill.
    stop_recorder

    nwtype -M ctrl -k q -m ctrl || true          # quit spt cleanly
    sleep 1
    kill "$KITTY_PID" 2>/dev/null || true; KITTY_PID=""
    kill "$SWAY_PID" 2>/dev/null || true; wait "$SWAY_PID" 2>/dev/null || true; SWAY_PID=""

    mkdir -p "$OUT_DIR"
    local gif="$OUT_DIR/$scene.gif"
    local inputs=(-i "$raw") first="[0]null"
    if [ -n "$WALLPAPER" ]; then inputs+=(-i "$RUN/frame.png"); first="$ON_WALL"; fi
    local film="$first,setpts=PTS/$SPEED,fps=$FPS,scale=$GIF_WIDTH:-1:flags=lanczos"
    # wf-recorder writes no frame while the screen is still, so the last one would only flash.
    film+=",tpad=stop_mode=clone:stop_duration=$HOLD"
    # Two passes: in one, ffmpeg keeps every frame in memory (gigabytes at 1920x1080).
    ffmpeg -hide_banner -loglevel error -y "${inputs[@]}" -filter_complex \
        "$film,palettegen=stats_mode=full:max_colors=255[p]" -map "[p]" -frames:v 1 "$RUN/palette.png"
    ffmpeg -hide_banner -loglevel error -y "${inputs[@]}" -i "$RUN/palette.png" -filter_complex \
        "$film[v];[v][$((${#inputs[@]} / 2))]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" "$gif"
    command -v gifsicle >/dev/null && gifsicle -O3 -b "$gif" 2>/dev/null || true
    [ "${KEEP_RAW:-0}" = 1 ] && cp "$raw" "$OUT_DIR/$scene.mkv"
    echo "  $gif  ($(du -h "$gif" | cut -f1))"
}

for s in "$@"; do
    echo "scene: $s"
    record_scene "$s"
done
