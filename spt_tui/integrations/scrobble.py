"""Scrobbling to ListenBrainz (https://listenbrainz.org, free, open).

A track counts as listened once it has *played* for half its length or four
minutes, whichever comes first (the usual rule; tracks under 30 s never count).
Played time is measured from the clock while the track is playing, so seeking
to the end does not fake a listen and a pause does not count.

* "Now playing" is sent when a track starts.
* A listen that cannot be sent (offline, server down) is kept in
  ``<data>/scrobble_queue.json`` and sent with the next one.
* The user token lives in the keyring (``service spt-tui``, account
  ``listenbrainz``) or in ``SPT_LISTENBRAINZ_TOKEN`` — never in spt_config.json.

Which providers scrobble: ``scrobble_providers`` in spt_config.json, by default
YouTube Music and local files. Spotify and Navidrome can report to ListenBrainz
on their own; scrobbling them here too would count every play twice.

All network calls run on a worker thread: ``Scrobbler.update`` (called from the
playback poll) never blocks.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
from typing import Callable, List, Optional, Tuple

from .. import __version__, config
from ..config import logger
from ..i18n import t as _t

API_ROOT = "https://api.listenbrainz.org"
TOKEN_ENV = "SPT_LISTENBRAINZ_TOKEN"
TOKEN_ACCOUNT = "listenbrainz"
QUEUE_FILE = "scrobble_queue.json"
QUEUE_MAX = 2000
DEFAULT_PROVIDERS = ("ytmusic", "local")
MIN_TRACK_MS = 30_000
FOUR_MINUTES_MS = 4 * 60 * 1000
# A poll gap longer than this is not counted as played (suspend, a stuck sync).
MAX_TICK_S = 10.0
POS_SLACK_S = 2.0          # a position may run this much ahead of the wall time (clock jitter)
BATCH = 50
SERVICES = {"ytmusic": "music.youtube.com", "spotify": "spotify.com"}


# ---------------------------------------------------------------- settings
def enabled(cfg: Optional[dict] = None) -> bool:
    if (os.getenv("SPT_SCROBBLE") or "").strip().lower() in ("0", "off", "false", "no"):
        return False
    if cfg is None:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    return cfg.get("scrobble", True) is not False


def providers_enabled(cfg: Optional[dict] = None) -> Tuple[str, ...]:
    if cfg is None:
        cfg = config.LOCAL_CFG if isinstance(config.LOCAL_CFG, dict) else {}
    raw = cfg.get("scrobble_providers")
    if isinstance(raw, (list, tuple)):
        return tuple(str(x).strip().lower() for x in raw if str(x).strip())
    return DEFAULT_PROVIDERS


def resolve_token(store=None, *, env=None) -> Tuple[Optional[str], Optional[str]]:
    """``(token, where)``, ``where`` = "env" | "keyring" | None. May touch the
    keyring: call it off the UI thread."""
    env = os.environ if env is None else env
    v = (env.get(TOKEN_ENV) or "").strip()
    if v:
        return v, "env"
    try:
        if store is None:
            from ..privacy.secret_store import default_store
            store = default_store()
        v = (store.get(TOKEN_ACCOUNT) or "").strip()
    except Exception:
        logger.exception("listenbrainz: token lookup failed")
        return None, None
    return (v, "keyring") if v else (None, None)


def store_token(value: str, store=None) -> Optional[str]:
    """Keep the token in the keyring. Returns the backend used, or None."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        if store is None:
            from ..privacy.secret_store import default_store
            store = default_store()
        return store.set(TOKEN_ACCOUNT, value)
    except Exception:
        logger.exception("listenbrainz: storing the token failed")   # never log the value
        return None


# ---------------------------------------------------------------- payloads
def due_ms(duration_ms: int) -> Optional[int]:
    """Played time after which the track counts, or None if it never does."""
    d = int(duration_ms or 0)
    if d and d < MIN_TRACK_MS:
        return None
    if not d:
        return FOUR_MINUTES_MS            # unknown length: the four-minute rule alone
    return min(d // 2, FOUR_MINUTES_MS)


def track_metadata(track: dict, provider_name: str = "") -> Optional[dict]:
    """ListenBrainz ``track_metadata`` for a Spotify-shaped track; None if it
    lacks a title or an artist (ListenBrainz rejects those)."""
    if not isinstance(track, dict):
        return None
    title = str(track.get("name") or "").strip()
    artists = [str(a.get("name")).strip() for a in (track.get("artists") or [])
               if isinstance(a, dict) and a.get("name")]
    if not title or not artists:
        return None
    info = {"media_player": "spt-tui", "submission_client": "spt-tui",
            "submission_client_version": __version__}
    try:
        dur = int(float(track.get("duration_ms") or 0))
    except (TypeError, ValueError, OverflowError):
        dur = 0                       # not a number: left out, not a crash (F3C-11)
    if dur > 0:
        info["duration_ms"] = dur
    if len(artists) > 1:
        info["artist_names"] = artists
    service = SERVICES.get(provider_name)
    if service:
        info["music_service"] = service
    if provider_name == "ytmusic" and track.get("id"):
        info["origin_url"] = f"https://music.youtube.com/watch?v={track['id']}"
    if provider_name == "spotify" and track.get("id"):
        info["spotify_id"] = f"https://open.spotify.com/track/{track['id']}"
    meta = {"artist_name": ", ".join(artists), "track_name": title, "additional_info": info}
    alb = track.get("album")
    if isinstance(alb, dict) and alb.get("name"):
        meta["release_name"] = str(alb["name"])
    return meta


class ScrobbleError(Exception):
    """``retry`` False: the server refused it for good (bad token).
    ``bad_data`` True: it refused *these listens* (malformed), not the account:
    drop them and go on with the rest."""
    def __init__(self, message: str, *, retry: bool = True, bad_data: bool = False):
        super().__init__(message)
        self.retry = retry and not bad_data
        self.bad_data = bad_data


class ListenBrainzClient:
    def __init__(self, token: str, *, session=None, root: str = API_ROOT, timeout: float = 10.0):
        self._token = token
        self._root = root.rstrip("/")
        self._timeout = timeout
        self._session = session

    def _http(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
        return self._session

    def _headers(self) -> dict:
        return {"Authorization": f"Token {self._token}",
                "User-Agent": f"spt-tui/{__version__} (https://github.com/naarvent/spt-tui)"}

    def validate(self) -> Tuple[bool, str]:
        """``(valid, user name or reason)``."""
        try:
            r = self._http().get(f"{self._root}/1/validate-token", headers=self._headers(),
                                 timeout=self._timeout)
            data = r.json() if r.content else {}
            if not isinstance(data, dict):
                data = {}              # a proxy's JSON that is not ListenBrainz's
        except Exception as exc:
            return False, _t("could not reach ListenBrainz ({})", type(exc).__name__)
        if r.status_code == 200 and data.get("valid"):
            return True, str(data.get("user_name") or "")
        return False, str(data.get("message") or f"HTTP {r.status_code}")

    def submit(self, listen_type: str, payload: List[dict]) -> None:
        try:
            r = self._http().post(f"{self._root}/1/submit-listens", headers=self._headers(),
                                  json={"listen_type": listen_type, "payload": payload},
                                  timeout=self._timeout)
        except Exception as exc:
            raise ScrobbleError(_t("network: {}", type(exc).__name__)) from exc
        if r.status_code == 200:
            # A captive portal answers 200 with its HTML page: only a JSON body
            # (or none) is ListenBrainz's OK; anything else keeps the queue (F3C-2).
            if getattr(r, "content", b""):
                try:
                    body = r.json()
                except Exception:
                    body = None
                if not isinstance(body, dict):
                    raise ScrobbleError(_t("unexpected answer from ListenBrainz"))
            return
        if r.status_code in (400, 401, 403):
            try:
                why = (r.json() or {}).get("error") or ""
            except Exception:
                why = ""
            # 400 = this payload is malformed; 401 = the token/account. 403 is not
            # in the submit-listens docs (only 400/401; the server's auth check
            # raises 401 even for a missing scope): it comes from a proxy/WAF or
            # a self-hosted setup. Treated like 401 on purpose: pause (the queue
            # is kept, nothing is lost) instead of hammering a server that
            # refuses us; Settings > Scrobbling re-checks and resumes.
            raise ScrobbleError(f"HTTP {r.status_code} {why}".strip(), retry=False,
                                bad_data=r.status_code == 400)
        raise ScrobbleError(f"HTTP {r.status_code}")


# ---------------------------------------------------------------- scrobbler
class Scrobbler:
    """Feed it the playback state; it decides what to send and sends it."""

    def __init__(self, *, client_factory: Optional[Callable[[], Optional[ListenBrainzClient]]] = None,
                 queue_path: Optional[str] = None, now: Callable[[], float] = time.time,
                 mono: Callable[[], float] = time.monotonic, threaded: bool = True,
                 on_error: Optional[Callable[[str], None]] = None,
                 meta_fn: Optional[Callable[[dict, str], Optional[dict]]] = None,
                 label: str = "listenbrainz"):
        # ``meta_fn`` builds what is sent for a track and ``label`` names the
        # destination in the log: Last.fm and the local history reuse this class
        # with their own client and queue file.
        self._meta_fn = meta_fn or track_metadata
        self._label = label
        self._client_factory = client_factory or self._default_client
        self._client: Optional[ListenBrainzClient] = None
        self._client_tried = False
        self._queue_path = queue_path or os.path.join(config.CACHE_DIR, QUEUE_FILE)
        self._now, self._mono = now, mono
        self._on_error = on_error
        self._lock = threading.Lock()
        # Current track bookkeeping.
        self._key: Optional[str] = None
        self._started_at = 0
        self._played_s = 0.0
        self._last_tick: Optional[float] = None
        self._last_pos: Optional[int] = None
        self._gone: Optional[tuple] = None        # (key, position) of the song that vanished from the state
        self._gone_pos = 0
        self._client_gen = 0              # bumped by reset_client (F3C-11)
        # Its own lock: _get_client runs under self._lock when not threaded.
        self._client_lock = threading.Lock()
        self._submitted = False
        self._meta: Optional[dict] = None
        self._dead = False                # the token was refused: stop until it changes
        self.sent = 0
        # Worker.
        self._jobs: "queue.Queue" = queue.Queue()
        self._threaded = threaded
        self._thread: Optional[threading.Thread] = None
        self._thread_lock = threading.Lock()      # the worker leaves, and a job arrives: decide both under it

    @staticmethod
    def _default_client() -> Optional[ListenBrainzClient]:
        token, _ = resolve_token()
        return ListenBrainzClient(token) if token else None

    def reset_client(self) -> None:
        """The token changed (Settings): look it up again and try again."""
        with self._lock:
            self._dead = False
        with self._client_lock:
            self._client, self._client_tried = None, False
            self._client_gen = getattr(self, "_client_gen", 0) + 1

    # -- state machine --------------------------------------------------- #
    def update(self, provider_name: str, track: Optional[dict], position_ms: int,
               duration_ms: int, is_playing: bool) -> None:
        if self._dead:
            return
        try:
            position_ms = int(position_ms or 0)
            duration_ms = int(duration_ms or 0)
        except (TypeError, ValueError, OverflowError):
            # A bad number must not raise inside the poll loop (F3C-11).
            position_ms, duration_ms = 0, 0
        now_m = self._mono()
        tid = (track or {}).get("uri") or (track or {}).get("id")
        key = f"{provider_name}:{tid}" if tid else None
        with self._lock:
            if key != self._key:
                self._last_tick = None
                self._last_pos = None
                if key is None:
                    # Nothing playing, or one poll that failed: the song is only forgotten when
                    # another one plays, or this one from an earlier point (see below).
                    if self._key is not None:
                        self._gone, self._key = (self._key, self._gone_pos), None
                    return
                if not is_playing:
                    # Only *shown* (paused at start, the last one played): not a listen yet.
                    return
                gone, self._gone = self._gone, None
                self._key = key
                if gone and gone[0] == key and position_ms >= gone[1]:
                    self._last_tick, self._last_pos, self._gone_pos = now_m, position_ms, position_ms
                    return              # the same listen goes on
                self._gone_pos = position_ms
                self._started_at = int(self._now())
                self._played_s = 0.0
                self._last_tick = now_m
                self._last_pos = int(position_ms or 0)
                self._submitted = False
                self._meta = self._meta_fn(track, provider_name)
                if self._meta is not None:
                    self._enqueue(("now", {"track_metadata": self._meta}))
                return
            self._gone_pos = position_ms
            if not is_playing:
                self._last_tick = None
                self._last_pos = None
                return
            if self._last_tick is not None:
                gap = max(0.0, now_m - self._last_tick)
                last_pos = getattr(self, "_last_pos", None)
                moved = (int(position_ms or 0) - last_pos) / 1000.0 if last_pos is not None else None
                if moved is not None and 0.0 <= moved <= gap + POS_SLACK_S:
                    # The song really advanced this much: counts whatever the poll interval
                    # (Spotify can be polled every 5-60 s; a 10 s cap per tick meant a song
                    # never counted as listened with a slow poll).
                    self._played_s += moved
                else:
                    # A seek, a loop or no position: only the wall time, capped.
                    self._played_s += min(gap, MAX_TICK_S)
            self._last_tick = now_m
            self._last_pos = int(position_ms or 0)
            # A loop of the same track: position back near 0 after a full play = a new listen.
            if self._submitted and int(position_ms or 0) < 3000 and self._played_s * 1000 > (duration_ms or 0) * 0.9 > 0:
                self._started_at = int(self._now())
                self._played_s = 0.0
                self._submitted = False
            need = due_ms(int(duration_ms or (track or {}).get("duration_ms") or 0))
            if (not self._submitted and self._meta is not None and need is not None
                    and self._played_s * 1000 >= need):
                self._submitted = True
                self._enqueue(("listen", {"listened_at": self._started_at, "track_metadata": self._meta}))

    # -- worker ---------------------------------------------------------- #
    def _enqueue(self, job) -> None:
        if not self._threaded:
            self._run(job)
            return
        with self._thread_lock:
            self._jobs.put(job)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, daemon=True, name="spt-scrobble")
                self._thread.start()

    def _loop(self) -> None:
        while True:
            try:
                job = self._jobs.get(timeout=30)
            except queue.Empty:
                with self._thread_lock:
                    if self._jobs.empty():
                        self._thread = None     # _enqueue starts a new worker from now on
                        return
                continue                         # a job slipped in as we timed out
            try:
                self._run(job)
            except Exception:
                logger.exception("scrobble worker failed")

    def _get_client(self) -> Optional[ListenBrainzClient]:
        with self._client_lock:
            if self._client_tried:
                return self._client
            self._client_tried = True
            gen = getattr(self, "_client_gen", 0)
        try:
            client = self._client_factory()
        except Exception:
            logger.exception("%s: could not build the client", self._label)
            client = None
        with self._client_lock:
            # A token changed while this one was being built: the next job
            # builds again with the new one, instead of keeping the old (F3C-11).
            if getattr(self, "_client_gen", 0) == gen:
                self._client = client
        return client

    def _run(self, job) -> None:
        kind, item = job
        client = self._get_client()
        if client is None:
            return                         # no token: scrobbling is simply off
        if kind == "now":
            try:
                client.submit("playing_now", [item])
            except ScrobbleError as exc:
                self._refused(exc)         # "now playing" is never queued
            return
        if kind == "flush":
            pending = self._load_queue()
            if pending:
                self._flush(client, pending)
            return
        pending = self._load_queue() + [item]
        self._flush(client, pending)

    def flush(self) -> None:
        """Send what is waiting on disk. Goes through the worker, like a new
        listen, so it never races it over the queue file (two senders would
        send twice and the last to save would win). Called at start (D21)."""
        self._enqueue(("flush", None))

    def _keep(self, exc: ScrobbleError, pending: List[dict]) -> None:
        """A transient or token error: keep what is left for later."""
        if exc.retry:
            logger.info("%s: %d listen(s) kept for later (%s)", self._label, len(pending), exc)
        else:
            self._refused(exc)
            # Keep them: a new token (Settings) sends them.
        self._save_queue(pending)

    def _drop(self, item: dict, exc: ScrobbleError) -> None:
        meta = item.get("track_metadata") or {}
        logger.warning("%s: a listen was rejected and dropped (%s): %s - %s", self._label, exc,
                       meta.get("artist_name", "?"), meta.get("track_name", "?"))

    def _flush(self, client, pending: List[dict]) -> None:
        while pending:
            batch = pending[:BATCH]
            try:
                client.submit("single" if len(batch) == 1 else "import", batch)
            except ScrobbleError as exc:
                if not exc.bad_data:
                    self._keep(exc, pending)
                    return
                # The server rejected the data, not the account. A malformed
                # listen kept at the head of the queue would block every later
                # one for ever: send this batch one by one and drop the bad ones.
                if len(batch) == 1:
                    self._drop(batch[0], exc)
                else:
                    for i, one in enumerate(batch):
                        try:
                            client.submit("single", [one])
                        except ScrobbleError as exc1:
                            if exc1.bad_data:
                                self._drop(one, exc1)
                                continue
                            self._keep(exc1, batch[i:] + pending[len(batch):])
                            return
                        self.sent += 1
                pending = pending[len(batch):]
                continue
            self.sent += len(batch)
            pending = pending[len(batch):]
        self._save_queue([])

    def _refused(self, exc: ScrobbleError) -> None:
        if exc.retry or getattr(exc, "bad_data", False):
            logger.info("%s: not sent (%s)", self._label, exc)
            return
        logger.warning("%s refused the request (%s); scrobbling paused", self._label, exc)
        self._dead = True
        if self._on_error is not None:
            try:
                self._on_error(str(exc))
            except Exception:
                logger.debug("scrobble error callback failed", exc_info=True)

    # -- offline queue --------------------------------------------------- #
    def _load_queue(self) -> List[dict]:
        try:
            with open(self._queue_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            logger.warning("scrobble queue unreadable; starting a new one (the old one is kept as .bad)")
            try:
                import shutil
                shutil.copy2(self._queue_path, self._queue_path + ".bad")
            except OSError:
                pass
            return []

    def _save_queue(self, items: List[dict]) -> None:
        try:
            if not items:
                if os.path.exists(self._queue_path):
                    os.remove(self._queue_path)
                return
            from ..library.local_library import atomic_write_json
            atomic_write_json(self._queue_path, items[-QUEUE_MAX:])
        except OSError:
            logger.exception("could not save the scrobble queue")

    def queued(self) -> int:
        return len(self._load_queue())
