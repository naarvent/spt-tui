"""Music providers and the choice of the active one.

The active provider is chosen, in priority order, by:

1. the ``SPT_PROVIDER`` environment variable;
2. ``"provider"`` in ``spt_config.json`` (also written by the Settings screen);
3. the default, ``"spotify"``.

Known names: ``spotify``, ``subsonic`` (Subsonic / OpenSubsonic servers such as
Navidrome), ``jellyfin``, ``ytmusic`` (YouTube Music) and ``local`` (a music folder on disk).

A provider whose optional dependency, binary or configuration is missing is
never fatal: :func:`create_provider` falls back to Spotify and returns a notice
that the UI shows on the status line.
"""

from __future__ import annotations

import os
from typing import Optional, Tuple

from .. import config
from ..config import logger
from .base import (  # noqa: F401
    CAPABILITY_LABELS,
    Capabilities,
    Provider,
    ProviderError,
    ProviderUnsupported,
    SpotifyShapedAdapter,
    empty_page,
    make_page,
)
from ..i18n import t as _t

DEFAULT_PROVIDER = "spotify"

# name -> (module, class). Imported lazily so a provider's optional
# dependencies are only touched when that provider is chosen.
_REGISTRY = {
    "spotify": ("spotify", "SpotifyProvider"),
    "subsonic": ("subsonic", "SubsonicProvider"),
    "jellyfin": ("jellyfin", "JellyfinProvider"),
    "ytmusic": ("ytmusic", "YTMusicProvider"),
    "local": ("local_files", "LocalFilesProvider"),
}

# Accepted spellings for the user-facing setting.
_ALIASES = {
    "spotify": "spotify",
    "subsonic": "subsonic", "navidrome": "subsonic", "opensubsonic": "subsonic",
    "jellyfin": "jellyfin",
    "ytmusic": "ytmusic", "youtube": "ytmusic", "youtube_music": "ytmusic",
    "yt": "ytmusic",
    "local": "local", "files": "local", "local_files": "local", "folder": "local",
}

PROVIDER_NAMES = tuple(_REGISTRY)


def normalize_provider_name(value) -> Optional[str]:
    """Canonical provider name for ``value``, or None if it is not known."""
    if not isinstance(value, str):
        return None
    return _ALIASES.get(value.strip().lower().replace(" ", "_"))


def resolve_provider_name() -> str:
    """The configured provider name (env > config > default)."""
    env = os.getenv("SPT_PROVIDER")
    if env and env.strip():
        name = normalize_provider_name(env)
        if name:
            return name
        logger.warning("Unknown SPT_PROVIDER=%r; using %s", env, DEFAULT_PROVIDER)
        return DEFAULT_PROVIDER
    cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    raw = cfg.get("provider")
    if raw:
        name = normalize_provider_name(raw)
        if name:
            return name
        logger.warning("Unknown provider %r in config; using %s", raw, DEFAULT_PROVIDER)
    return DEFAULT_PROVIDER


def provider_class(name: str):
    import importlib
    mod_name, cls_name = _REGISTRY[name]
    mod = importlib.import_module(f"{__name__}.{mod_name}")
    return getattr(mod, cls_name)


def create_provider(name: Optional[str] = None) -> Tuple[Provider, Optional[str]]:
    """Instantiate the chosen provider.

    Returns ``(provider, notice)``. ``notice`` is None normally; when the
    chosen provider cannot be used it explains why, and the provider returned
    is Spotify instead. Never raises for a missing optional dependency."""
    name = normalize_provider_name(name) if name else resolve_provider_name()
    name = name or DEFAULT_PROVIDER
    if name != DEFAULT_PROVIDER:
        reason = None
        try:
            prov = provider_class(name)()
            reason = prov.unavailable_reason()
            if not reason:
                logger.info("Active provider: %s", name)
                return prov, None
            try:
                prov.close()
            except Exception:
                logger.exception("closing unavailable provider %s failed", name)
        except Exception as exc:
            logger.exception("Could not create provider %s", name)
            reason = str(exc) or type(exc).__name__
        notice = (_t("Provider '{}' is unavailable: {} Falling back to Spotify.", name, reason))
        logger.warning(notice)
        return provider_class(DEFAULT_PROVIDER)(), notice
    return provider_class(DEFAULT_PROVIDER)(), None


def create_named(name: str) -> Provider:
    """Instantiate exactly ``name`` (no fallback). Raises ProviderError with
    the reason when it is unknown or cannot be used. Used by the hot switch."""
    canon = normalize_provider_name(name)
    if not canon:
        raise ProviderError(_t("Unknown provider '{}'.", name))
    try:
        prov = provider_class(canon)()
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError(_t("could not start: {}", exc or type(exc).__name__)) from exc
    reason = prov.unavailable_reason()
    if reason:
        try:
            prov.close()
        except Exception:
            logger.exception("closing unavailable provider %s failed", canon)
        raise ProviderError(reason)
    return prov


def env_override() -> Optional[str]:
    """The provider forced by SPT_PROVIDER (canonical name), if set and valid."""
    env = os.getenv("SPT_PROVIDER")
    return normalize_provider_name(env) if env and env.strip() else None


PROVIDER_DESCRIPTIONS = {
    "spotify": "Spotify (Web API, Premium for playback)",
    "subsonic": "Subsonic / Navidrome server",
    "jellyfin": "Jellyfin server",
    "ytmusic": "YouTube Music (no account, local library)",
    "local": "Local files (a music folder on this computer)",
}


def provider_status(name: str, *, which=None, find_spec=None, secret_store=None) -> dict:
    """Cheap, side-effect-free readiness check for the provider picker.

    Returns ``{"name", "usable", "issues"}``: ``usable`` is False when the
    provider cannot start at all (missing package / configuration); ``issues``
    lists what is missing, including things that only disable playback (mpv,
    yt-dlp). No network, no subprocess other than a keyring lookup."""
    import shutil
    import importlib.util
    which = which or shutil.which
    find_spec = find_spec or importlib.util.find_spec
    cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    issues, usable = [], True

    def _has_module(mod):
        try:
            return find_spec(mod) is not None
        except Exception:
            return False

    spotify_ok = bool(config.CLIENT_ID) or (
        os.path.exists(config.CACHE_PATH) and os.path.getsize(config.CACHE_PATH) > 0)
    if name == "spotify" and not spotify_ok:
        issues.append(_t("Spotify credentials not set (sign-in needed)"))
    if name in ("subsonic", "jellyfin"):
        url = os.getenv(f"SPT_{name.upper()}_URL") or cfg.get(f"{name}_url")
        user = os.getenv(f"SPT_{name.upper()}_USER") or cfg.get(f"{name}_user")
        if not url or not user:
            usable = False
            issues.append(_t("missing config (server URL / user)"))
        else:
            pw = os.getenv(f"SPT_{name.upper()}_PASSWORD")
            if not pw:
                try:
                    from ..privacy.secret_store import default_store
                    password_account = importlib.import_module(f"{__name__}.{name}").password_account
                    store = secret_store or default_store()
                    pw = store.get(password_account(str(url).rstrip("/"), user))
                except Exception:
                    logger.exception("provider_status: password lookup failed")
                    pw = None
            if not pw:
                usable = False
                issues.append(_t("missing password (Settings or {})", f"SPT_{name.upper()}_PASSWORD"))
        if not which("mpv"):
            issues.append(_t("missing mpv (no playback)"))
    elif name == "ytmusic":
        if not _has_module("ytmusicapi"):
            usable = False
            issues.append(_t("missing ytmusicapi"))
        if not which("mpv"):
            issues.append(_t("missing mpv (no playback)"))
        if not which("yt-dlp"):
            issues.append(_t("missing yt-dlp (no playback)"))
        else:
            from ..youtube.ytdlp_opts import missing_text
            js = missing_text()
            if js:
                issues.append(js)
    elif name == "local":
        from .local_files import music_dirs
        dirs = music_dirs()
        if not any(os.path.isdir(d) for d in dirs):
            usable = False
            issues.append(_t("music folder not found ({})", ", ".join(dirs)))
        if not _has_module("mutagen"):
            issues.append(_t("missing mutagen (names come from the file paths)"))
        if not which("mpv"):
            issues.append(_t("missing mpv (no playback)"))
    return {"name": name, "usable": usable, "issues": issues}


def save_provider_choice(name: str) -> bool:
    """Persist ``name`` as the configured provider. False if it is unknown or could not be written
    (it still holds for this session)."""
    canon = normalize_provider_name(name)
    if not canon:
        return False
    if not isinstance(config.LOCAL_CFG, dict):
        config.LOCAL_CFG = {}
    config.LOCAL_CFG["provider"] = canon
    return config.save_local_config(config.LOCAL_CFG) is not False
