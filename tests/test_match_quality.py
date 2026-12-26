"""Matching quality (Spotify song -> YouTube Music candidate), offline.

A corpus of hard cases (live / remix / sped up / acoustic / instrumental
versions, covers, same title by another artist, credits split differently,
third artist, durations, official song vs video, accents, CJK, titles that
contain "Live" or "Cover" as a word) run through the real ``TrackMatcher``
with a fake search. ``measure()`` gives the precision table (also used by
the before/after comparison of the 2026-11-26 matching work); the checks
pin each case and the cache migration (old ``not_found`` searched again,
alternatives kept for doubtful matches).

Run standalone:  python tests/test_match_quality.py   (add --table to print it)
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import os, sys, json, tempfile, shutil, traceback
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spt_tui.spotify import spotify_import as si

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS" if cond else "FAIL"), "-", name, (("  :: " + detail) if detail and not cond else ""))


def cand(cid, name, artists, album="", secs=200, kind="song"):
    return {"id": cid, "uri": f"ytmusic:track:{cid}", "type": "track", "name": name,
            "artists": [{"name": a} for a in artists], "album": {"name": album, "id": None},
            "duration_ms": secs * 1000, "_match_kind": kind}


def src(name, artists, album="", secs=200):
    return {"name": name, "artists": list(artists), "album": album, "duration_ms": secs * 1000}


# (key, spotify song, strict candidates, lax-only candidates, expected id or None)
# None = no candidate is the same recording: it must not be "matched".
CORPUS = [
    ("live_vs_studio_pick_studio", src("Bohemian Rhapsody", ["Queen"], "A Night At The Opera", 354),
     [cand("live", "Bohemian Rhapsody (Live Aid)", ["Queen"], "Live Aid", 355),
      cand("studio", "Bohemian Rhapsody", ["Queen"], "Greatest Hits", 355)], [], "studio"),
    ("only_live_for_studio", src("Wonderwall", ["Oasis"], "(What's The Story) Morning Glory?", 258),
     [cand("live", "Wonderwall (Live at Knebworth)", ["Oasis"], "Knebworth 1996", 259)], [], None),
    ("live_src_pick_live", src("Hotel California - Live", ["Eagles"], "Hell Freezes Over", 430),
     [cand("studio", "Hotel California", ["Eagles"], "Hotel California", 391),
      cand("live", "Hotel California (Live)", ["Eagles"], "Hell Freezes Over", 431)], [], "live"),
    ("live_src_only_studio_same_len", src("Creep - Live", ["Radiohead"], "Live", 239),
     [cand("studio", "Creep", ["Radiohead"], "Pablo Honey", 239)], [], None),
    ("en_vivo_only", src("Mediterráneo", ["Joan Manuel Serrat"], "Mediterráneo", 215),
     [cand("vivo", "Mediterráneo (En Vivo)", ["Joan Manuel Serrat"], "En Directo", 216)], [], None),
    ("sped_up_only", src("Somebody That I Used To Know", ["Gotye", "Kimbra"], "Making Mirrors", 244),
     [cand("sped", "Somebody That I Used To Know (Sped Up)", ["Gotye", "Kimbra"], "", 243)], [], None),
    ("remix_src_vs_original", src("Bitch, Don't Kill My Vibe - International Remix / Explicit Version",
                                  ["Kendrick Lamar", "Emeli Sandé"], "good kid, m.A.A.d city", 285),
     [cand("orig", "Bitch, Don't Kill My Vibe", ["Kendrick Lamar"], "good kid, m.A.A.d city", 290)], [], None),
    ("acoustic_version_only", src("Photograph", ["Ed Sheeran"], "x", 258),
     [cand("acu", "Photograph (Acoustic Version)", ["Ed Sheeran"], "Photograph", 257)], [], None),
    ("instrumental_version_only", src("Lose Yourself", ["Eminem"], "8 Mile", 326),
     [cand("ins", "Lose Yourself (Instrumental Version)", ["Eminem"], "8 Mile", 326)], [], None),
    ("demo_only", src("Yellow", ["Coldplay"], "Parachutes", 269),
     [cand("demo", "Yellow (Demo)", ["Coldplay"], "Parachutes (Deluxe)", 268)], [], None),
    ("slowed_reverb_upload", src("Heather", ["Conan Gray"], "Kid Krow", 198),
     [], [cand("slow", "Heather slowed + reverb", ["Conan Gray"], "", 199, "upload")], None),
    ("8d_upload", src("Blinding Lights", ["The Weeknd"], "After Hours", 200),
     [], [cand("8d", "Blinding Lights [8D AUDIO]", ["The Weeknd"], "", 201, "upload")], None),
    ("karaoke_upload", src("Someone Like You", ["Adele"], "21", 285),
     [], [cand("kar", "Adele - Someone Like You (Karaoke Version)", ["Sing King"], "", 285, "upload")], None),
    ("cover_other_artist", src("Hallelujah", ["Jeff Buckley"], "Grace", 414),
     [cand("cov", "Hallelujah", ["Pentatonix"], "A Pentatonix Christmas", 414)], [], None),
    ("same_title_other_artist", src("Intro", ["The xx"], "xx", 127),
     [cand("other", "Intro", ["M83"], "Hurry Up, We're Dreaming", 128)], [], None),
    ("combined_artist_credit", src("Get Lucky", ["Daft Punk", "Pharrell Williams", "Nile Rodgers"],
                                   "Random Access Memories", 369),
     [cand("gl", "Get Lucky", ["Nile Rodgers, Pharrell Williams & Daft Punk"], "", 368)], [], "gl"),
    ("third_artist_only", src("GRAVITY (FEAT. TYLER, THE CREATOR)", ["Brent Faiyaz", "Dahi", "Tyler, The Creator"],
                              "WASTELAND", 220),
     [cand("gr", "Gravity", ["Tyler, The Creator"], "", 221, "official_video")], [], "gr"),
    ("duration_25s_off", src("LOOSE CHANGE", ["Brent Faiyaz"], "WASTELAND", 246),
     [cand("lc", "LOOSE CHANGE", ["Brent Faiyaz"], "WASTELAND", 221)], [], None),
    ("duration_2s_off", src("Glimpse of Us", ["Joji"], "SMITHEREENS", 233),
     [cand("gou", "Glimpse of Us", ["Joji"], "SMITHEREENS", 235)], [], "gou"),
    ("tie_official_song_over_video", src("Levitating", ["Dua Lipa"], "", 203),
     [cand("omv", "Levitating", ["Dua Lipa"], "", 203, "official_video"),
      cand("atv", "Levitating", ["Dua Lipa"], "", 203, "song")], [], "atv"),
    ("tie_song_over_upload", src("Ojitos Lindos", ["Bad Bunny", "Bomba Estéreo"], "", 258),
     [], [cand("ugc", "Ojitos Lindos", ["Bad Bunny"], "", 258, "upload"),
          cand("song", "Ojitos Lindos", ["Bad Bunny"], "", 258, "song")], "song"),
    ("accents", src("Mediterráneo", ["Joan Manuel Serrat"], "Mediterráneo", 215),
     [cand("med", "Mediterraneo", ["Joan Manuel Serrat"], "Mediterraneo", 214)], [], "med"),
    ("cjk_same_script", src("夜に駆ける", ["YOASOBI"], "THE BOOK", 261),
     [cand("yoru", "夜に駆ける", ["YOASOBI"], "THE BOOK", 261)], [], "yoru"),
    ("cjk_romanised_title", src("夜に駆ける", ["YOASOBI"], "THE BOOK", 261),
     [cand("yoru_r", "Yoru ni Kakeru", ["YOASOBI"], "THE BOOK", 261)], [], "yoru_r"),
    ("remastered_suffix", src("Bohemian Rhapsody - Remastered 2011", ["Queen"], "A Night At The Opera", 354),
     [cand("br", "Bohemian Rhapsody", ["Queen"], "A Night At The Opera", 355)], [], "br"),
    ("soundtrack_suffix", src('Lose Yourself - From "8 Mile" Soundtrack', ["Eminem"], "8 Mile", 326),
     [cand("ly", "Lose Yourself", ["Eminem"], "8 Mile", 327)], [], "ly"),
    ("live_is_a_title_word", src("Live Forever", ["Oasis"], "Definitely Maybe", 276),
     [cand("lf", "Live Forever", ["Oasis"], "Definitely Maybe", 277)], [], "lf"),
    ("cover_is_a_title_word", src("Cover Me Up", ["Jason Isbell"], "Southeastern", 262),
     [cand("cmu", "Cover Me Up", ["Jason Isbell"], "Southeastern", 262)], [], "cmu"),
    ("remix_both_sides", src("Despacito - Remix", ["Luis Fonsi", "Daddy Yankee", "Justin Bieber"],
                             "Despacito Feat. Justin Bieber (Remix)", 229),
     [cand("orig", "Despacito", ["Luis Fonsi", "Daddy Yankee"], "VIDA", 229),
      cand("rmx", "Despacito (Remix)", ["Luis Fonsi", "Daddy Yankee", "Justin Bieber"], "", 230)], [], "rmx"),
    ("radio_edit_by_duration", src("Titanium (feat. Sia) - Radio Edit", ["David Guetta", "Sia"], "Nothing but the Beat", 245),
     [cand("ext", "Titanium (feat. Sia) (Extended)", ["David Guetta"], "Nothing but the Beat", 330),
      cand("radio", "Titanium (feat. Sia)", ["David Guetta"], "Nothing but the Beat", 245)], [], "radio"),
    ("live_src_named_venue", src("Bohemian Rhapsody - Live At Wembley Stadium / July 1986", ["Queen"],
                                 "Live At Wembley Stadium", 358),
     [cand("studio", "Bohemian Rhapsody", ["Queen"], "A Night At The Opera", 355),
      cand("wem", "Bohemian Rhapsody (Live)", ["Queen"], "Live At Wembley Stadium", 358)], [], "wem"),
    ("ugc_lyrics_video_only", src("Rare Upload Song", ["Bedroom Artist"], "Demo Tape", 181),
     [], [cand("lyr", "Rare Upload Song (Lyrics)", ["Bedroom Artist"], "", 182, "upload")], "lyr"),
    ("with_credit", src("Stay (with Justin Bieber)", ["The Kid LAROI", "Justin Bieber"], "F*CK LOVE 3", 141),
     [cand("stay", "Stay", ["The Kid LAROI", "Justin Bieber"], "F*CK LOVE 3: OVER YOU", 142)], [], "stay"),
    ("lax_video_without_duration", src("LOOSE CHANGE", ["Brent Faiyaz"], "WASTELAND", 226),
     [cand("song", "LOOSE CHANGE", ["Brent Faiyaz"], "WASTELAND", 246)],
     [cand("vid", "LOOSE CHANGE", ["Brent Faiyaz"], "", 0, "official_video")], None),
    ("unicode_styled_slowed_upload", src("LOOSE CHANGE", ["Brent Faiyaz"], "WASTELAND", 246),
     [], [cand("sty", "Brent Faiyaz - LOOSE CHANGE (\U0001d4c8\U0001d4c1\U0001d45c\U0001d4cc\U0001d452\U0001d4b9 + "
                    "\U0001d4c7\U0001d452\U0001d4cb\U0001d452\U0001d4c7\U0001d4b7\U0001d452\U0001d4b9)",
                    ["Brent Faiyaz"], "", 246, "upload")], None),
    ("instrumental_other_track", src("Supervillain Theme (Instrumental)", ["Madvillain", "Madlib", "MF DOOM"],
                                     "Madvillainy Demo Tape", 50),
     [cand("dnf", "Do Not Fire! (Instrumental)", ["Madvillain", "Madlib"], "Madvillainy Demo Tape", 53)], [], None),
    ("nightcore_upload", src("Angel With A Shotgun", ["The Cab"], "Symphony Soldier", 223),
     [], [cand("nc", "Nightcore - Angel With A Shotgun", ["The Cab"], "", 180, "upload")], None),
]


class CorpusProvider:
    """Answers every query of one case: strict -> the songs, lax -> songs + videos."""
    name = "fake"

    def __init__(self, strict, lax):
        self.strict, self.lax, self.calls = strict, lax, []

    def import_search(self, query, kind="track", *, lax=False):
        self.calls.append((query, lax))
        return [dict(c) for c in (self.strict + self.lax if lax else self.strict)]


def run_case(module, case, cache_dir):
    key, s, strict, lax, _ = case
    prov = CorpusProvider(strict, lax)
    m = module.TrackMatcher(prov, cache_path=os.path.join(cache_dir, key + ".json"),
                            min_interval=0, sleep=lambda x: None)
    return m.match_track(dict(s, id="sp_" + key)), prov


def measure(module=si):
    """Per case outcome + totals: right (matched to the expected id), false
    (matched to anything else, or matched when nothing is right), and the
    rest (doubtful / not found, right or wrong)."""
    d = tempfile.mkdtemp(prefix="spt_matchq_")
    try:
        out, tot = {}, {"right": 0, "false": 0, "doubtful_right": 0, "doubtful_wrong": 0,
                        "rejected_ok": 0, "missed": 0}
        for case in CORPUS:
            key, exp = case[0], case[4]
            r, _ = run_case(module, case, d)
            got = (r.get("track") or {}).get("id")
            st = r["status"]
            if st == "matched":
                k = "right" if got == exp and exp is not None else "false"
            elif st == "doubtful":
                k = "doubtful_right" if got == exp and exp is not None else "doubtful_wrong"
            else:
                k = "rejected_ok" if exp is None else "missed"
            tot[k] += 1
            out[key] = (st, got, r.get("score"), k)
        m = tot["right"] + tot["false"]
        tot["precision_matched"] = round(tot["right"] / m, 3) if m else 1.0
        return out, tot
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_corpus():
    out, tot = measure()
    for key, (st, got, score, k) in out.items():
        exp = next(c[4] for c in CORPUS if c[0] == key)
        if exp is None:
            check(f"{key}: not matched", st != "matched", f"{st} {got} {score}")
        elif key == "cjk_romanised_title":
            # No romaniser: two scripts, same artist and length -> doubtful
            # (asked in the review card), never matched by itself (P8, 2026-11-26).
            check(f"{key}: doubtful with the right song (asked)", st == "doubtful" and got == exp,
                  f"{st} {got} {score}")
        else:
            check(f"{key}: matched to {exp}", st == "matched" and got == exp, f"{st} {got} {score}")
    check("corpus: no false match at all", tot["false"] == 0, json.dumps(tot))


def test_version_tags():
    v = si.version_tags
    check("(Live Aid) -> live", v("Bohemian Rhapsody (Live Aid)") == {"live"})
    check("'Live Forever' is a title, not a tag", v("Live Forever") == frozenset())
    check("'Cover Me Up' is a title, not a tag", v("Cover Me Up") == frozenset())
    check("dash suffix with 'Version' keeps the remix tag",
          v("X - International Remix / Explicit Version") == {"remix"})
    check("bare 'slowed + reverb' (upload title)", v("Song slowed + reverb") == {"slowed", "reverb"})
    check("(Official Video) / Remastered are not versions",
          v("Song (Official Video)") == frozenset() and v("Song - Remastered 2011") == frozenset())
    check("spaced / styled letters: s l o w e d + r e v e r b e d",
          v("conan gray- heather (s l o w e d + r e v e r b)") == {"slowed", "reverb"}
          and v("X (\U0001d4c8\U0001d4c1\U0001d45c\U0001d4cc\U0001d452\U0001d4b9 + reverbed)") == {"slowed", "reverb"})
    check("karaoke counts as instrumental", v("Song (Karaoke Version)") == {"instrumental"})
    check("query keeps the version word", si.build_query(
        {"name": "Bohemian Rhapsody - Live Aid", "artists": ["Queen"]}) == "Bohemian Rhapsody live Queen")
    check("plain query unchanged", si.build_query(
        {"name": "Get Lucky (feat. Pharrell Williams)", "artists": ["Daft Punk"]}) == "Get Lucky Daft Punk")


def test_searches_and_cache():
    d = tempfile.mkdtemp(prefix="spt_matchq_")
    try:
        # A doubtful strict result also gets the lax search; a miss also the title alone.
        prov = CorpusProvider([cand("x", "Intro", ["M83"], "", 300)], [])
        m = si.TrackMatcher(prov, cache_path=os.path.join(d, "c.json"), min_interval=0, sleep=lambda x: None)
        r = m.match_track({"id": "s1", "name": "Intro", "artists": ["The xx"], "album": "xx", "duration_ms": 127000})
        check("miss: strict, lax, then title alone", [c[1] for c in prov.calls] == [False, True, False]
              and prov.calls[-1][0] == "Intro", repr(prov.calls))
        check("new entries carry the algorithm version", r.get("algo") == si.MATCH_ALGO, repr(r))
        prov = CorpusProvider([cand("ok", "Glimpse of Us", ["Joji"], "SMITHEREENS", 233)], [])
        m = si.TrackMatcher(prov, cache_path=os.path.join(d, "c2.json"), min_interval=0, sleep=lambda x: None)
        m.match_track({"id": "s2", "name": "Glimpse of Us", "artists": ["Joji"], "album": "SMITHEREENS",
                       "duration_ms": 233000})
        check("a clean match: one search only", len(prov.calls) == 1, repr(prov.calls))

        # Strict only finds a doubtful one: the lax search (videos) is tried too and wins.
        prov = CorpusProvider([cand("cov", "Song", ["Other Band"], "", 200)],
                              [cand("omv", "Song", ["Band"], "", 201, "official_video")])
        m = si.TrackMatcher(prov, cache_path=os.path.join(d, "c4.json"), min_interval=0, sleep=lambda x: None)
        r = m.match_track({"id": "s4", "name": "Song", "artists": ["Band"], "album": "", "duration_ms": 200000})
        check("doubtful after the songs filter -> lax search finds the real one",
              r["status"] == "matched" and r["track"]["id"] == "omv", repr(r))

        # Doubtful: the next best candidates are kept (cache and report).
        prov = CorpusProvider([cand("a", "Song (Live)", ["Band"], "", 200), cand("b", "Song (Acoustic)", ["Band"], "", 200),
                               cand("c", "Song", ["Band"], "", 200, "upload")], [])
        m = si.TrackMatcher(prov, cache_path=os.path.join(d, "c3.json"), min_interval=0, sleep=lambda x: None)
        r = m.match_track({"id": "s3", "name": "Song - Demo", "artists": ["Band"], "album": "", "duration_ms": 200000})
        alts = r.get("alternatives") or []
        check("doubtful keeps alternatives", r["status"] == "doubtful" and len(alts) == 2
              and all("score" in a and a["track"].get("id") for a in alts), repr(r))
        check("…and the pick is not among them", r["track"]["id"] not in {a["track"]["id"] for a in alts})

        # Migration: an old cache (no "algo") keeps matched/doubtful, re-searches not_found once.
        path = os.path.join(d, "old.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"tracks": {"old_ok": {"status": "matched", "score": 0.9, "track": {"id": "keep"}},
                                  "old_dbt": {"status": "doubtful", "score": 0.6, "track": {"id": "keepd"}},
                                  "old_nf": {"status": "not_found", "score": 0.1, "track": None}},
                       "albums": {"al": {"status": "matched"}}, "artists": {}, "playlists": {"P": "local1"}}, f)
        prov = CorpusProvider([cand("found", "Glimpse of Us", ["Joji"], "SMITHEREENS", 233)], [])
        m = si.TrackMatcher(prov, cache_path=path, min_interval=0, sleep=lambda x: None)
        s = {"name": "Glimpse of Us", "artists": ["Joji"], "album": "SMITHEREENS", "duration_ms": 233000}
        a = m.match_track(dict(s, id="old_ok")); b = m.match_track(dict(s, id="old_dbt"))
        check("old matched/doubtful kept without searching", a["track"]["id"] == "keep"
              and b["track"]["id"] == "keepd" and not prov.calls, repr(prov.calls))
        c = m.match_track(dict(s, id="old_nf"))
        check("old not_found searched again with the new algorithm", c["status"] == "matched"
              and c["track"]["id"] == "found" and len(prov.calls) == 1, repr(c))
        n = len(prov.calls); m.match_track(dict(s, id="old_nf"))
        check("…only once (now cached as algo 2)", len(prov.calls) == n)
        m.save()
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        check("migration loses nothing (albums, playlists kept)", saved["albums"] == {"al": {"status": "matched"}}
              and saved["playlists"] == {"P": "local1"} and len(saved["tracks"]) == 3)
        nf = {"id": "fresh_nf", "name": "Zzqx", "artists": ["Nobody"], "album": "", "duration_ms": 1000}
        prov.strict = []
        m.match_track(nf); n = len(prov.calls); m.match_track(nf)
        check("a new not_found stays cached", len(prov.calls) == n)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_ytmusic_match_kind():
    from spt_tui.providers.ytmusic import YTMusicProvider

    class YT:
        def search(self, query, filter=None, limit=20):
            rows = [{"resultType": "song", "videoId": "a1", "title": "S", "artists": [{"name": "A"}],
                     "videoType": "MUSIC_VIDEO_TYPE_ATV", "duration_seconds": 100}]
            if filter is None:
                rows += [{"resultType": "video", "videoId": "v1", "title": "S", "artists": [{"name": "A"}],
                          "videoType": "MUSIC_VIDEO_TYPE_OMV", "duration_seconds": 100},
                         {"resultType": "video", "videoId": "u1", "title": "A - S", "artists": [{"name": "chan"}],
                          "videoType": "MUSIC_VIDEO_TYPE_UGC", "duration_seconds": 100}]
            return rows

    class Player:
        def unavailable_reason(self): return None
        def close(self): pass

    p = YTMusicProvider(client=YT(), player=Player(), which=lambda n: "/usr/bin/" + n)
    kinds = {t["id"]: t.get("_match_kind") for t in p.import_search("S A", "track", lax=True)}
    check("candidates say song / official_video / upload",
          kinds == {"a1": "song", "v1": "official_video", "u1": "upload"}, repr(kinds))
    known = [t for t in p._known.values() if t.get("id") == "a1"]
    check("the remembered track is not tagged (a copy is)", known and "_match_kind" not in known[0], repr(known))
    strict = p.import_search("S A", "track")
    check("strict search tagged too", [t.get("_match_kind") for t in strict] == ["song"])
    check("the cached pick drops the tag (_min_track)", "_match_kind" not in si._min_track(strict[0]))


def print_table(before, after):
    print(f"{'case':38} {'before':28} {'after':28}")
    for key in after[0]:
        b, a = before[0].get(key), after[0][key]
        fmt = lambda x: f"{x[0]:9} {str(x[1])[:8]:8} {x[2]:.2f}" if x else "-"  # noqa: E731
        print(f"{key:38} {fmt(b):28} {fmt(a):28}")
    print("before:", before[1]); print("after: ", after[1])


if __name__ == "__main__":
    for fn in (test_version_tags, test_corpus, test_searches_and_cache, test_ytmusic_match_kind):
        try:
            fn()
        except Exception:
            traceback.print_exc()
            check(fn.__name__ + " raised", False)
    if "--table" in sys.argv:
        print_table(measure(), measure())
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    sys.exit(1 if failed else 0)
