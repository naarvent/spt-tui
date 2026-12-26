"""What's new card (update_check.whats_new + app WhatsNewScreen), against the
fake GitHub of test_update_e2e (``SPT_UPDATE_API``, never the real one):

  * fresh install: records the version, no request, no card;
  * first start of a newer version: GET releases/tags/v<version>, the body
    is returned; same version again: nothing;
  * no release (404), offline, empty body: None and NOT marked seen (retried);
  * update check off: nothing at all;
  * the app: the card opens with the notes, is marked seen, fits 70x20,
    Esc closes, the next start shows nothing; Spanish title.

Run standalone:  python tests/test_whats_new.py
"""
import _isolate  # noqa: F401  (private data dir; before any spt_tui import)
import asyncio, os, sys, time, traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_update_e2e as E                     # noqa: E402
from spt_tui import config                       # noqa: E402
from spt_tui.system import update_check as uc  # noqa: E402

check = E.check
ON = {"SPT_UPDATE_CHECK": "on"}
NOTES = "## Added\n\n- **Shiny** thing\n- Another one\n\n" + "\n".join(f"- line {i}" for i in range(40))


def test_logic(base):
    os.environ[uc.API_ENV] = base
    E.reset()
    E.State.notes = {"v2.0.0": NOTES}
    config.LOCAL_CFG = {}
    r = uc.whats_new(env=ON, current="2.0.0")
    check("fresh install: no notes", r is None)
    check("fresh install: version recorded", config.LOCAL_CFG.get(uc.SEEN_KEY) == "2.0.0", str(config.LOCAL_CFG))
    check("fresh install: no request", not E.State.hits, str(E.State.hits))

    r = uc.whats_new(env=ON, current="2.0.0")
    check("same version: nothing, no request", r is None and not E.State.hits)

    config.LOCAL_CFG = {uc.SEEN_KEY: "1.0.0"}
    r = uc.whats_new(env=ON, current="2.0.0")
    check("newer version: the release body", r == NOTES.strip(), repr(r)[:80])
    check("asks releases/tags/v2.0.0", any(h.endswith("/releases/tags/v2.0.0") for h in E.State.hits), str(E.State.hits))
    check("not marked seen by whats_new itself", config.LOCAL_CFG.get(uc.SEEN_KEY) == "1.0.0")

    config.LOCAL_CFG = {uc.SEEN_KEY: "1.0.0"}
    r = uc.whats_new(env=ON, current="2.1.0")          # no such release on the server -> 404
    check("no release: None, still unseen (retried)", r is None and config.LOCAL_CFG.get(uc.SEEN_KEY) == "1.0.0")

    E.State.notes = {"v2.0.0": "   "}
    r = uc.whats_new(env=ON, current="2.0.0")
    check("empty body: None", r is None)

    E.State.hits = []
    r = uc.whats_new(env={"SPT_UPDATE_CHECK": "off"}, current="2.0.0")
    check("check off: None, no request", r is None and not E.State.hits)

    os.environ[uc.API_ENV] = f"http://127.0.0.1:{E.free_port()}/repos/naarvent/Spotify-TUI"
    r = uc.whats_new(env=ON, current="2.0.0")
    check("offline: None, still unseen", r is None and config.LOCAL_CFG.get(uc.SEEN_KEY) == "1.0.0")
    os.environ[uc.API_ENV] = base


async def scenario_app(base):
    from spt_tui.app import SptPy
    from spt_tui.app.update_screen import WhatsNewScreen
    from spt_tui import i18n
    import test_esc_flows as T

    class App(SptPy):
        def __init__(self):
            super().__init__()
            self.spotify = T.Fake()

    async def wait_for(pred, secs=6.0):
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            if pred():
                return True
            await asyncio.sleep(0.1)
        return pred()

    cur = uc.current_version()
    os.environ[uc.API_ENV] = base
    os.environ["SPT_UPDATE_CHECK"] = "on"
    real_detect = uc.detect_install
    try:
        uc.detect_install = lambda tag="", **kw: uc.Install("git", "git pull", False)
        E.reset(latest="v" + cur)                       # nothing newer: no update card
        E.State.notes = {"v" + cur: NOTES}
        config.LOCAL_CFG = {uc.SEEN_KEY: "0.0.1"}
        app = App()
        async with app.run_test(size=(70, 20)) as pilot:
            ok = await wait_for(lambda: _isolate.showing(app, WhatsNewScreen))
            check("app: the card opens on the first start of a new version", ok, str(app.screen))
            if ok:
                await pilot.pause(0.3)
                card = app.screen.query_one("#wn_card")
                r = card.region
                check("app: the card fits 70x20", r.x >= 0 and r.y >= 0 and r.right <= 70 and r.bottom <= 20, str(r))
                check("app: title names the version", cur in str(card.border_title))
                body = app.screen.query_one("#wn_body")
                check("app: the body has the focus (keys scroll it)", app.screen.focused is body, str(app.screen.focused))
                await pilot.press("pagedown")
                await pilot.pause(0.2)
                check("app: PgDn scrolls the notes", body.scroll_y > 0, str(body.scroll_y))
                check("app: marked seen", config.LOCAL_CFG.get(uc.SEEN_KEY) == cur, str(config.LOCAL_CFG))
                await pilot.press("escape")
                await pilot.pause(0.3)
                check("app: Esc closes", not isinstance(app.screen, WhatsNewScreen))
        app = App()
        async with app.run_test(size=(70, 20)) as pilot:
            await pilot.pause(1.5)
            check("app: next start shows nothing", not isinstance(app.screen, WhatsNewScreen))
        # Spanish
        config.LOCAL_CFG = {uc.SEEN_KEY: "0.0.1", "language": "es"}
        prev = i18n.language()
        i18n.set_language("es")
        try:
            app = App()
            async with app.run_test(size=(70, 20)) as pilot:
                ok = await wait_for(lambda: _isolate.showing(app, WhatsNewScreen))
                title = str(app.screen.query_one("#wn_card").border_title) if ok else ""
                check("app/es: Spanish title", "Novedades" in title, title)
        finally:
            i18n.set_language(prev)
    finally:
        uc.detect_install = real_detect
        os.environ["SPT_UPDATE_CHECK"] = "off"
        E.State.notes = {}


def main():
    srv, base = E.start_server()
    try:
        try:
            test_logic(base)
        except Exception:
            check("test_logic crashed", False, traceback.format_exc())
        try:
            asyncio.run(scenario_app(base))
        except Exception:
            check("scenario_app crashed", False, traceback.format_exc())
    finally:
        srv.shutdown()
        os.environ.pop(uc.API_ENV, None)
    bad = [r for r in E.RESULTS if not r[1]]
    print(f"\n{len(E.RESULTS) - len(bad)}/{len(E.RESULTS)} checks passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
