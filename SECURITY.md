# Security Policy

## Supported versions

Security fixes are made for the latest stable release.

| Version | Supported |
| --- | --- |
| 1.x | ✅ |
| < 1.0 | ❌ |

## Reporting a vulnerability

**Please do not open a public issue for a security problem.**

Report it privately with GitHub's [private vulnerability reporting](https://github.com/naarvent/spt-tui/security/advisories/new) (Security tab > *Report a vulnerability*).

Please include:

- what is affected (version, provider, operating system);
- steps to reproduce, or a proof of concept;
- the impact you expect (for example credential exposure or code execution);
- any suggested fix.

You can expect an acknowledgement within a few days. Once the problem is confirmed we will work on a fix, publish a new release and credit you in the advisory if you wish. Please give us reasonable time to fix it before disclosing it publicly.

## What is in scope

- Leaking or mishandling of secrets: Spotify Client Secret and OAuth tokens, Subsonic passwords, the Spicy Lyrics key, the `librespot` credentials.
- Unsafe handling of data from a server or provider (for example a crafted Subsonic response, a TTML lyrics file, or a playlist URL) that could lead to code execution, arbitrary file writes or reads.
- Problems in the installer or the release workflow that could ship a tampered build.

Out of scope: issues that need an already compromised machine or account, denial of service by a server you configured yourself, and weaknesses of third-party services (Spotify, YouTube, your Subsonic server).

## Good practice for users

- Keep the data directory private. It holds `spt_config.json`, token caches and logs (see [Limitations and security](https://github.com/naarvent/spt-tui/wiki/Limitations-and-Security) in the wiki).
- Passwords and keys belong in the system keyring or in environment variables, never in `spt_config.json`. The optional Spotify Client secret typed in the sign-in form goes to the system keyring; only when there is no usable keyring (no backend, no `secret-tool`, or the keyring refused it, e.g. locked) is it stored in clear text in `spt_config.json`, and in that case the app warns you. Leave it empty (PKCE) or use `SPOTIPY_CLIENT_SECRET` to avoid storing it at all.
- `SPT_MPV_LOG=<file>` (mpv diagnostics, off by default) logs every stream URL mpv opens. On Linux/macOS the credential parameters (Subsonic user, token, salt, password; tokens and API keys) are masked before the line reaches the file. On Windows mpv writes the file itself: a Subsonic stream URL there carries your user name, token and salt, so do not share that file as it is.
- If you ever shared a token, key or log by mistake, **regenerate it** (Spotify dashboard, Subsonic user, Spicy Lyrics dashboard).
