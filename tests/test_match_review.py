"""Second round of the matching (decisions of 2026-11-26), offline:

* more than 15 s apart is no candidate at all (``DURATION_DISCARD_MS``); 10-15 s
  is at most doubtful; ≤3 s still perfect;
* titles in two scripts (夜に駆ける / Yoru ni Kakeru) with the same artist and
  length are doubtful (asked) instead of not found, and only then;
* every cache entry keeps the Spotify song (``src``) for the review card;
* ``pending_doubtful`` / ``resolve_doubtful`` + ``LocalLibrary.replace_track``:
  the answer is remembered (never asked or searched again, also by Send to
  Navidrome's matcher) and the marked copies are swapped / removed, a song
  liked by hand is left alone;
* ``recheck_old``: entries of an older ``MATCH_ALGO`` are searched again on
  request only; the library copy is swapped; nothing found keeps the old song as
  doubtful; a user answer is never re-checked;
* ``search_ranked`` does not touch the cache.

Run standalone:  python tests/test_match_review.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import json, os, sys, tempfile, shutil, traceback
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spt_tui.spotify import spotify_import as si
from spt_tui.library.local_library import LocalLibrary

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def cand(cid, name, artists, album="", secs=200, kind="song"):
    return {"id": cid, "uri": f"ytmusic:track:{cid}", "type": "track", "name": name,
            "artists": [{"name": a} for a in artists], "album": {"name": album, "id": None},
            "duration_ms": secs * 1000, "_match_kind": kind}


def src(sid, name, artists, album="", secs=200):
    return {"id": sid, "name": name, "artists": list(artists), "album": album, "duration_ms": secs * 1000}


class Prov:
    """Answers every search with ``self.results`` (strict and lax alike)."""
    name = "ytmusic"

    def __init__(self, results, library=None):
        self.results, self.calls, self.library = list(results), [], library

    def import_search(self, query, kind="track", *, lax=False):
        self.calls.append((query, lax))
        return [dict(c) for c in self.results]


def matcher(prov, d, name="c.json"):
    return si.TrackMatcher(prov, cache_path=os.path.join(d, name), min_interval=0, sleep=lambda s: None)


def test_duration_and_scripts():
    s = src("x", "LOOSE CHANGE", ["Brent Faiyaz"], "WASTELAND", 246)
    check("16 s apart: no candidate (score 0)",
          si.score_candidate(s, cand("a", "LOOSE CHANGE", ["Brent Faiyaz"], "WASTELAND", 230)) == 0.0)
    sc = si.score_candidate(s, cand("a", "LOOSE CHANGE", ["Brent Faiyaz"], "WASTELAND", 234))
    check("12 s apart: doubtful, not matched", si.DOUBT <= sc < si.ACCEPT, str(sc))
    sc = si.score_candidate(s, cand("a", "LOOSE CHANGE", ["Brent Faiyaz"], "WASTELAND", 244))
    check("2 s apart: matched", sc >= si.ACCEPT, str(sc))
    d = tempfile.mkdtemp(prefix="spt_rv_")
    try:
        prov = Prov([cand("far", "LOOSE CHANGE", ["Brent Faiyaz"], "WASTELAND", 300)])
        r = matcher(prov, d).match_track(s)
        check("only a 54 s-off candidate: not found, nothing offered",
              r["status"] == "not_found" and not r.get("alternatives") and r["track"] is None, repr(r))
        prov = Prov([cand("near", "LOOSE CHANGE", ["Brent Faiyaz"], "WASTELAND", 234),
                     cand("far", "LOOSE CHANGE (Extended)", ["Brent Faiyaz"], "WASTELAND", 330)])
        r = matcher(prov, d, "c2.json").match_track(s)
        check("12 s off doubtful, the 84 s one not among its alternatives",
              r["status"] == "doubtful" and r["track"]["id"] == "near"
              and all(a["track"]["id"] != "far" for a in r.get("alternatives") or []), repr(r))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    y = src("y", "夜に駆ける", ["YOASOBI"], "THE BOOK", 261)
    sc = si.score_candidate(y, cand("r", "Yoru ni Kakeru", ["YOASOBI"], "THE BOOK", 261))
    check("two scripts, same artist and length: doubtful (asked)", si.DOUBT <= sc < si.ACCEPT, str(sc))
    sc = si.score_candidate(y, cand("r", "Yoru ni Kakeru", ["YOASOBI"], "THE BOOK", 240))
    check("two scripts but 21 s off: nothing", sc == 0.0, str(sc))
    sc = si.score_candidate(y, cand("r", "Idol", ["YOASOBI"], "THE BOOK", 268))
    check("two scripts, another song of the artist (7 s off): not offered as doubtful", sc < si.DOUBT, str(sc))
    sc = si.score_candidate(y, cand("r", "Yoru ni Kakeru", ["Someone Else"], "", 261))
    check("two scripts, another artist: not doubtful", sc < si.DOUBT, str(sc))
    check("same script stays a real comparison (Idol vs Intro)",
          si.score_candidate(src("z", "Idol", ["YOASOBI"], "", 200), cand("r", "Intro", ["YOASOBI"], "", 200)) < si.ACCEPT)
    check("ø / ß are Latin letters", not si._cross_script("sigur ros hoppipolla", "hoppípolla ø ß"))


def test_src_kept_and_search_ranked():
    d = tempfile.mkdtemp(prefix="spt_rv_")
    try:
        prov = Prov([cand("ok", "Glimpse of Us", ["Joji"], "SMITHEREENS", 233)])
        m = matcher(prov, d)
        s = src("s1", "Glimpse of Us", ["Joji"], "SMITHEREENS", 233)
        m.match_track(s)
        e = m.cache["tracks"]["s1"]
        check("a new entry keeps the Spotify song", e.get("src", {}).get("name") == "Glimpse of Us"
              and e["src"]["duration_ms"] == 233000 and e["src"]["artists"] == ["Joji"], repr(e))
        check("candidate kind kept for the card", e["track"].get("kind") == "song", repr(e["track"]))
        m.cache["tracks"]["old"] = {"status": "matched", "score": 1.0, "track": {"id": "v"}}
        m.match_track(src("old", "Old", ["A"], "", 100))
        check("an old entry gets its src filled on a cache hit, no search",
              m.cache["tracks"]["old"].get("src", {}).get("name") == "Old" and len(prov.calls) == 1)
        before = dict(m.cache["tracks"])
        r = m.search_ranked(src("s9", "Glimpse of Us", ["Joji"], "SMITHEREENS", 233))
        check("search_ranked: ranked list, cache untouched", r and r[0][1]["id"] == "ok"
              and m.cache["tracks"] == before, repr(r))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def lib_with(d, liked, playlists):
    lib = LocalLibrary("ytmusic", path=os.path.join(d, "lib.json"))
    lib.add("tracks", liked)
    ids = []
    for name, tracks in playlists:
        pid = lib.create_playlist(name)["id"]
        lib.set_tracks(pid, tracks)
        ids.append(pid)
    return lib, ids


def doubt(t):
    return dict(t, import_status="doubtful")


def test_resolve_and_replace():
    d = tempfile.mkdtemp(prefix="spt_rv_")
    try:
        bad = cand("bad", "Song (Live)", ["Band"], "", 200)
        good = cand("good", "Song", ["Band"], "", 200)
        other = cand("other", "Other", ["Band"], "", 100)
        lib, (p1, p2) = lib_with(d, [doubt(bad), other],
                                 [("P1", [other, doubt(bad), other]), ("P2", [bad])])
        m = matcher(Prov([]), d)
        m.cache["tracks"]["s1"] = {"status": "doubtful", "score": 0.7,  # algo 1: old
                                   "track": si._min_track(bad), "src": {"name": "Song"},
                                   "alternatives": [{"score": 0.6, "track": si._min_track(good)}]}
        m.cache["tracks"]["s2"] = {"status": "doubtful", "score": 0.6, "track": si._min_track(other),
                                   "src": {"name": "Other"}}
        m.cache["tracks"]["s3"] = {"status": "doubtful", "score": 0.6, "track": si._min_track(other), "user": "chosen"}
        check("pending_doubtful: undecided doubtful only", sorted(s for s, _ in si.pending_doubtful(m.cache))
              == ["s1", "s2"])
        n = si.resolve_doubtful(m, lib, "s1", good, 0.6)
        e = m.cache["tracks"]["s1"]
        check("choice remembered: matched, user=chosen, no alternatives",
              e["status"] == "matched" and e["user"] == "chosen" and e["track"]["id"] == "good"
              and "alternatives" not in e, repr(e))
        liked = [t["id"] for t in lib.items("tracks")]
        check("Liked: the marked copy swapped in place, unmarked", liked == ["other", "good"]
              and not lib.items("tracks")[1].get("import_status"), repr(lib.items("tracks")))
        check("P1: swapped in place", [t["id"] for t in lib.playlist(p1)["tracks"]] == ["other", "good", "other"])
        check("P2: an unmarked copy (added by hand) left alone", [t["id"] for t in lib.playlist(p2)["tracks"]] == ["bad"])
        check("count of changed entries", n == 2, str(n))
        # Asked again? never: the matcher returns the decision without searching.
        prov = Prov([bad])
        m2 = matcher(prov, d)
        r = m2.match_track(src("s1", "Song", ["Band"], "", 200), retry_not_found=True, recheck_old=True)
        check("a decided song is never searched again (also on re-check)",
              r["track"]["id"] == "good" and r["status"] == "matched" and not prov.calls, repr(r))
        # None of these: removed from the library, remembered as not found.
        lib.add("tracks", [doubt(cand("zz", "Z", ["Q"]))])
        m.cache["tracks"]["s4"] = {"status": "doubtful", "score": 0.6, "track": si._min_track(cand("zz", "Z", ["Q"]))}
        si.resolve_doubtful(m, lib, "s4", None)
        check("none of these: gone from Liked, cache user=none",
              "zz" not in [t["id"] for t in lib.items("tracks")]
              and m.cache["tracks"]["s4"]["status"] == "not_found" and m.cache["tracks"]["s4"]["user"] == "none")
        # Choice already liked: the marked copy is just removed (no duplicate).
        lib.add("tracks", [doubt(cand("dup", "D", ["Q"]))])
        m.cache["tracks"]["s5"] = {"status": "doubtful", "score": 0.6, "track": si._min_track(cand("dup", "D", ["Q"]))}
        si.resolve_doubtful(m, lib, "s5", other, 0.6)
        ids = [t["id"] for t in lib.items("tracks")]
        check("choice already liked: no duplicate", ids.count("other") == 1 and "dup" not in ids, repr(ids))
        check("pending_count reads the file", si.pending_count(m.cache_path) == 1, str(si.pending_count(m.cache_path)))
    finally:
        shutil.rmtree(d, ignore_errors=True)


class Source:
    def __init__(self, liked, playlists=None):
        self.liked, self.pls = liked, playlists or {}

    def liked_tracks(self):
        return list(self.liked)

    def playlist_tracks(self, pid):
        return list(self.pls[pid])


def test_recheck_old():
    d = tempfile.mkdtemp(prefix="spt_rv_")
    try:
        kendrick = src("k1", "Bitch, Don't Kill My Vibe - International Remix / Explicit Version",
                       ["Kendrick Lamar", "Emeli Sandé"], "good kid, m.A.A.d city", 285)
        album = cand("orig", "Bitch, Don't Kill My Vibe", ["Kendrick Lamar"], "good kid, m.A.A.d city", 290)
        remix = cand("rmx", "Bitch, Don't Kill My Vibe (International Remix)", ["Kendrick Lamar", "Emeli Sandé"],
                     "", 285)
        lib, _ = lib_with(d, [album, cand("hand", "Mine", ["Me"])], [])
        prov = Prov([album, remix], library=lib)
        m = matcher(prov, d)
        old = {"status": "matched", "score": 0.95, "track": si._min_track(album)}       # algo 1 (no "algo")
        m.cache["tracks"]["k1"] = dict(old)
        r = si.SpotifyImporter(Source([kendrick]), prov, matcher=m, report_path=os.path.join(d, "r.json")).run(
            [{"kind": "liked"}])
        check("default: an old match is kept (no search)", not prov.calls
              and m.cache["tracks"]["k1"]["track"]["id"] == "orig", repr(prov.calls))
        r = si.SpotifyImporter(Source([kendrick]), prov, matcher=m, report_path=os.path.join(d, "r.json"),
                               recheck_old=True).run([{"kind": "liked"}])
        e = m.cache["tracks"]["k1"]
        check("re-check: searched again, the real remix wins", prov.calls and e["track"]["id"] == "rmx"
              and e["algo"] == si.MATCH_ALGO, repr(e))
        ids = [t["id"] for t in lib.items("tracks")]
        check("re-check: the wrong copy in Liked swapped (same place), a song liked by hand stays",
              ids == ["hand", "rmx"], repr(ids))
        check("re-check counted in the summary", r["summary"].get("rechecked_changed") == 1, repr(r["summary"]))
        n = len(prov.calls)
        si.SpotifyImporter(Source([kendrick]), prov, matcher=m, report_path=os.path.join(d, "r.json"),
                           recheck_old=True).run([{"kind": "liked"}])
        check("re-check twice: the new entry is not searched again", len(prov.calls) == n)

        # Re-check finds nothing now: the old song stays, as doubtful (asked).
        m.cache["tracks"]["w1"] = {"status": "matched", "score": 0.9, "algo": 2,
                                   "track": si._min_track(cand("old", "Wasteland Song", ["Brent Faiyaz"], "", 200))}
        lib.add("tracks", [cand("old", "Wasteland Song", ["Brent Faiyaz"], "", 200)])
        prov.results = []
        r2 = m.match_track(src("w1", "Wasteland Song", ["Brent Faiyaz"], "", 200), recheck_old=True)
        check("re-check with no result: old song kept as doubtful, previous_id for the library mark",
              r2["status"] == "doubtful" and r2["track"]["id"] == "old" and r2.get("previous_id") == "old"
              and m.cache["tracks"]["w1"].get("rechecked"), repr(r2))
        check("…and it is pending review", "w1" in [s for s, _ in si.pending_doubtful(m.cache)])

        # Another Spotify song still uses the old video: the copy is not touched.
        m.cache["tracks"]["a"] = {"status": "matched", "track": {"id": "shared"}}
        check("id_in_use sees the other song", m.id_in_use("shared", except_sid="b")
              and not m.id_in_use("shared", except_sid="a"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_reimport_entry_without_source():
    """An entry with only status / score / track (old cache, or the Spotify data dropped after
    30 days): importing the song again brings the data back and asks again."""
    d = tempfile.mkdtemp(prefix="spt_rv_")
    try:
        song = src("s1", "I'll Be Missing You", ["P. Diddy"], "No Way Out", 302)
        have = cand("v1", "I'll Be Missing You (feat. 112)", ["P. Diddy"], "Hits", 302)
        bare = {"status": "doubtful", "score": 0.74, "track": si._min_track(have)}
        lib, _ = lib_with(d, [doubt(have)], [])
        prov = Prov([have], library=lib)
        first = matcher(prov, d)
        first.cache["tracks"]["s1"] = dict(bare)
        first.save()
        m = matcher(prov, d)                       # read from disk, as the next start would
        si.SpotifyImporter(Source([song]), prov, matcher=m, report_path=os.path.join(d, "r.json")).run(
            [{"kind": "liked"}])
        e = matcher(prov, d).cache["tracks"]["s1"]           # what was written
        check("reimport: the Spotify data is back and saved", (e.get("src") or {}).get("name") == song["name"]
              and e["src"]["artists"] == song["artists"] and e["src"]["duration_ms"] == 302000, repr(e))
        check("…without searching again or changing the match", not prov.calls and e["status"] == "doubtful"
              and e["score"] == 0.74 and e["track"]["id"] == "v1", repr((prov.calls, e)))
        check("…and it is asked again", [s for s, _ in si.pending_doubtful(matcher(prov, d).cache)] == ["s1"])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_entries_without_source_are_counted_not_asked():
    d = tempfile.mkdtemp(prefix="spt_rv_")
    try:
        have = si._min_track(cand("v1", "Song", ["A"]))
        bare = {"status": "doubtful", "score": 0.7, "track": have}
        full = dict(bare, src={"name": "Song", "artists": ["A"], "album": "", "duration_ms": 200000})
        cache = {"tracks": {"bare": bare, "full": full, "answered": dict(bare, user=True)}}
        check("no data: not asked", [s for s, _ in si.pending_doubtful(cache)] == ["full"])
        check("…but listed as unreviewable (answered ones are not)", si.unreviewable_doubtful(cache) == ["bare"])
        path = os.path.join(d, "c.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cache, f)
        before = open(path, encoding="utf-8").read()
        check("both counts read from the file", (si.pending_count(path), si.unreviewable_count(path)) == (1, 1))
        check("…which is left as it was", open(path, encoding="utf-8").read() == before)
    finally:
        shutil.rmtree(d, ignore_errors=True)


ALL = [test_duration_and_scripts, test_src_kept_and_search_ranked, test_resolve_and_replace, test_recheck_old,
       test_reimport_entry_without_source, test_entries_without_source_are_counted_not_asked]


def main():
    for fn in ALL:
        try:
            fn()
        except Exception:
            check(fn.__name__ + " (crashed)", False, traceback.format_exc())
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("\n==== SUMMARY (match_review) ====")
    print(f"{passed}/{len(RESULTS)} checks passed")
    for name, ok, detail in RESULTS:
        if not ok:
            print("  FAIL:", name, "::", (detail or "").strip().splitlines()[-1] if detail else "")
    return passed == len(RESULTS)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
