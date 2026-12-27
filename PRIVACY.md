# Privacy policy

spt-tui is a program you run on your own computer. Its authors run no server for it and receive none of your data.

## What it keeps on your computer
In its data folder (on Linux, `~/.local/share/spt-tui`):

- the sign-in token of your own Spotify app, and your settings (keys and passwords go to the system keyring when there is one);
- temporary caches: covers, playlist lists and song matches;
- your listening history, recently played and saved sessions;
- logs.

Spotify content is kept only as a temporary cache needed to run the app.

## What leaves your computer
Only what a feature you use needs:

- **Spotify**: the requests the app makes with your sign-in.
- **A server you set up** (Navidrome, Jellyfin, WebDAV): your own music and playlists.
- **Only if you turn them on**: scrobbles to ListenBrainz or Last.fm, your current song to Discord, lyrics look-ups (never for Spotify songs).
- **GitHub**: the update check, which sends nothing about you.

Nothing is sold, and nothing is used for advertising or to train AI models.

## Disconnecting your Spotify account
Settings › Privacy › **Disconnect Spotify** deletes, at once, the token, saved logins, caches and listening history.
To revoke the permission on Spotify's side too: <https://www.spotify.com/account/apps/>.
Music and playlists you copied to your own library or server are yours to delete there.

## Contact
<https://github.com/naarvent/spt-tui/issues>
