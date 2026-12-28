# spt-tui

[![Tests](https://github.com/naarvent/spt-tui/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/naarvent/spt-tui/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-27e1c1.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-27e1c1.svg)
[![Release](https://img.shields.io/github/v/release/naarvent/spt-tui?color=27e1c1)](https://github.com/naarvent/spt-tui/releases)

A music player for the terminal, written in Python. It plays your Navidrome, Subsonic or Jellyfin server, your own files, Spotify and YouTube Music.

![spt-tui: search, open an album, play it, lyrics, karaoke and visualizer](assets/demo.gif)

The terminal is [kitty](https://sw.kovidgoyal.net/kitty/) with a see-through background. The songs, artists and lyrics are invented. There are more recordings in the [demo page](https://github.com/naarvent/spt-tui/wiki/Demo).

- [Installation](#installation)
  - [Windows](#windows)
  - [Linux and macOS](#linux-and-macos)
  - [Coming from 1.0](#coming-from-10)
- [Connecting to Spotify](#connecting-to-spotify)
- [Usage](#usage)
  - [Features](#features)
  - [Sources](#sources)
- [Configuration](#configuration)
- [Limitations](#limitations)
  - [Third-party tools](#third-party-tools)
  - [Spotify and its rules](#spotify-and-its-rules)
- [Libraries used](#libraries-used)
- [Development](#development)
- [Community](#community)
- [Star history](#star-history)
- [License](#license)

## Installation

The command is `spt`.

### Windows

Download the installer from the [Releases page](https://github.com/naarvent/spt-tui/releases/latest). It brings `mpv`, and you do not need Python.

### Linux and macOS

You need Python 3.10 or newer, [pipx](https://pipx.pypa.io) and [`mpv`](https://mpv.io):

```bash
pipx install "spt-tui[subsonic] @ git+https://github.com/naarvent/spt-tui.git"
```

To update, run

```bash
pipx upgrade spt-tui
```

- For YouTube Music, install `spt-tui[ytmusic,subsonic]` instead.
- For the visualizer, install `cava`.
- Jellyfin needs no extra (`subsonic` adds `keyring`, for the password).

macOS is experimental: it passes the tests in CI, but nobody has tried it by hand on a real Mac yet. The packages for each system are in the [installation page](https://github.com/naarvent/spt-tui/wiki/Installation).

### Coming from 1.0

> [!IMPORTANT]
> **Coming from 1.0?** The app used to be called Spotify-TUI. Run `pipx uninstall spotify-tui`, install it as above, and [move your data folder](https://github.com/naarvent/spt-tui/wiki/Installation#data-folder) to keep your settings.

## Connecting to Spotify

Skip this if you do not use Spotify: on the first start press `Esc`, then `P`, and choose another source.

Spotify asks each person to use their own developer app. The first start shows these steps too:

1. Open the [Spotify dashboard](https://developer.spotify.com/dashboard) with a **Premium** account and create an app. Leave the word "Spotify" out of its name.
1. Add `http://127.0.0.1:9999/callback` to its Redirect URIs and save.
1. Run `spt` and type the **Client ID**. Leave the Client secret empty: it is not needed.
1. Accept the permissions in the browser. If it cannot return to spt-tui by itself, copy the address of that page and paste it in the app.

To play, Spotify needs a device: its official app, a speaker, or the [local player](https://github.com/naarvent/spt-tui/wiki/Local-Player) of spt-tui. Press `d` to choose it.

## Usage

Run `spt`. These keys are enough to start, and `?` shows [all of them](https://github.com/naarvent/spt-tui/wiki/Keyboard-Shortcuts):

| Key | Does |
| --- | --- |
| `/` | Search |
| `Enter` | Open or play |
| `Space` · `n` · `p` | Pause · next · previous |
| `c` · `Ctrl+C` | Add to the queue · see the queue |
| `l` · `k` | Lyrics · karaoke |
| `v` | Visualizer |
| `P` | Change the source |
| `<` | Settings |
| `Esc` | Back |
| `Ctrl+Q` | Quit |

```bash
spt --provider local    # start with a source: spotify, ytmusic, subsonic, jellyfin or local
spt --paths             # where the settings, the log and the data are
spt --help
```

### Features

- Several sources in one interface: press `P` to change
- Browse your whole Navidrome or Jellyfin library
- Send your files and playlists to Navidrome
- Synced lyrics and word-by-word karaoke ([not with Spotify](#spotify-and-its-rules))
- Audio visualizer through `cava`, from 10 to 500 fps or with no limit
- Playlists: create, edit, reorder, export, copy between sources, import from Spotify
- Offline copies from your server
- Radio, artist pages and listening stats
- Search in several sources at once
- Crossfade, gapless and equalizer for everything that plays through `mpv`
- Media keys, and scrobbling to ListenBrainz and Last.fm
- Your own colours and keys, and a transparent background
- In English and Spanish

### Sources

| | Subsonic / Navidrome | Jellyfin | Local files | Spotify | YouTube Music |
| --- | :---: | :---: | :---: | :---: | :---: |
| **You need** | your server | your server | a folder | Premium and [your own developer app](https://github.com/naarvent/spt-tui/wiki/Providers) | [third-party tools](#third-party-tools) |
| **Plays through** | `mpv` | `mpv` | `mpv` | a Spotify device | `mpv` + `yt-dlp` |
| **Likes and playlists** | on the server | on the server | on this computer | in your account | on this computer |
| **Synced lyrics** | ✅ | ✅ | ✅ | ❌ | ✅ |
| **Radio** | ✅ | ✅ | – | ✅ | ✅ |
| **Offline copies** | ✅ | ✅ | already local | ❌ | ✅ |

**Leaving Spotify, or using both?** *Import from Spotify* brings your own playlists over, also from a Free account. [How it works](https://github.com/naarvent/spt-tui/wiki/Spotify-Data-Export).

### From a terminal or a status bar

`spt now`, `spt next`, `spt prev`, `spt toggle` control the running app (Linux, needs `playerctl`); `spt doctor` checks the setup, `spt backup [folder]` saves your playlists and liked songs, and `spt theme import FILE.json` loads a theme.

Waybar module:

```json
"custom/spt": { "exec": "spt now --waybar", "return-type": "json", "interval": 5, "on-click": "spt toggle" }
```

## Configuration

Everything is in Settings (`<`), and the keys in `Ctrl+K`. It is saved in `spt_config.json`, inside the [data folder](https://github.com/naarvent/spt-tui/wiki/Installation#data-folder). You can also edit it by hand with spt-tui closed. What you leave out keeps its default:

```json
{
  "provider": "subsonic",
  "subsonic_url": "https://music.example.org",
  "subsonic_user": "alice",
  "music_dir": "~/Music",
  "language": "en",
  "accent_color": "purple",
  "transparent_background": true,
  "visualizer_fps": 60,
  "crossfade_s": 4
}
```

`accent_color` is a preset (`teal`, `blue`, `purple`, `pink`, `red`, `orange`, `yellow`, `green`, `white`) or a colour like `"#27e1c1"`. Passwords do not go in this file: type them in Settings, and they are kept in the system keyring. [What happens without one](https://github.com/naarvent/spt-tui/wiki/Limitations-and-Security).

## Limitations

- Playing Spotify needs Premium and a device. spt-tui controls it through the Web API, which does not send audio.
- Spotify has no lyrics and no offline copies here ([why](#spotify-and-its-rules)).
- YouTube Music has no account: its likes and playlists stay on this computer.
- Not every song has lyrics.

### Third-party tools

YouTube Music needs `yt-dlp` and `ytmusicapi`, and playing Spotify inside spt-tui needs `librespot`. They are unofficial, and the services' terms may not allow them. The Windows installer does not include them, and none runs until you accept its notice. You decide, and you are responsible for how you use them. [What each one does](https://github.com/naarvent/spt-tui/wiki/Third-Party-Tools).

### Spotify and its rules

[Privacy policy](PRIVACY.md) · [Terms of use](TERMS.md). Playing Spotify inside spt-tui uses [Spotify Soloist](https://developer.spotify.com/documentation/soloist) (Spotify's own player, your own API key) or librespot, whichever you choose.

spt-tui talks to Spotify through its official Web API, with your own developer app. Its [Developer Policy](https://developer.spotify.com/policy) does not allow an app to be integrated with content from other services, *"including but not limited to song lyrics"*. That is why there are no lyrics while Spotify is playing, and why its songs do not appear next to other sources' in the search. Spotify's audio is never downloaded.

**Why was this repository private for a while?** In December 2026 Spotify published new developer terms. Going through them, we saw that some of what spt-tui did was not allowed, lyrics above all. We hid the repository until that was fixed. The history starts at 1.2 because the earlier versions used parts of Spotify that are not meant for apps.

## Libraries used

- [Textual](https://github.com/Textualize/textual) and [Rich](https://github.com/Textualize/rich): the interface
- [textual-image](https://github.com/lnqs/textual-image) and [Pillow](https://github.com/python-pillow/Pillow): covers
- [Spotipy](https://github.com/spotipy-dev/spotipy): the Spotify Web API
- [Mutagen](https://github.com/quodlibet/mutagen): audio tags

The sound comes from [mpv](https://mpv.io) and the visualizer from [cava](https://github.com/karlstav/cava).

## Development

```bash
git clone https://github.com/naarvent/spt-tui.git
cd spt-tui
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -e ".[ytmusic,subsonic]"
python -m spt_tui                  # run it
python tests/run_all.py            # run the tests
```

The recordings are made with [scripts/demo](scripts/demo). spt-tui is inspired by [spotify-tui](https://github.com/Rigellute/spotify-tui), which is written in Rust.

## Community

- [Report a bug or ask for a feature](https://github.com/naarvent/spt-tui/issues)
- [Contributing guide](CONTRIBUTING.md)
- [Report a security problem in private](SECURITY.md)
- [Wiki](https://github.com/naarvent/spt-tui/wiki) and [changelog](CHANGELOG.md)

## Star history

<a href="https://www.star-history.com/?type=date&legend=top-left&repos=naarvent%2Fspt-tui">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=naarvent/spt-tui&type=date&theme=dark&legend=top-left" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=naarvent/spt-tui&type=date&legend=top-left" />
    <img alt="Star history of spt-tui" src="https://api.star-history.com/chart?repos=naarvent/spt-tui&type=date&legend=top-left" />
  </picture>
</a>

## License

MIT. See [LICENSE](LICENSE).

spt-tui is an independent project, not affiliated with or endorsed by Spotify, Google, YouTube or any other service. Their names are trademarks of their owners.
