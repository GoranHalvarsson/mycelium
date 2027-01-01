"""Optional two-server browser rehearsal. No live origins, credentials or model calls."""
import argparse
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import sync_playwright

from mycelium import live, live_web, showcase

LIVE = "https://demo.sprites.app"
REPLAY = "https://replay.example.org/mycelium/"


@contextmanager
def serving(server):
    with server:
        thread = Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def check(browser, recording, root):
    errors, visits = [], []
    static = ThreadingHTTPServer(("127.0.0.1", 0), showcase.Preview)
    static.page = showcase.build_page(recording, LIVE)
    studio = live.Studio(root, archive=True)
    # Force the rolling cooldown without needing a connector or model files.
    for sid in ("visitorA", "visitorB"):
        studio.budget.charge(sid, "write")
    context = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
    context.set_default_timeout(10000)
    context.on("page", lambda page: page.on("pageerror", lambda e: errors.append(str(e))))

    def local_only(route):
        url = route.request.url
        if url in targets:
            visits.append(url)
            if "referer" in route.request.headers:
                errors.append("Unexpected referrer")
            route.fulfill(status=302, headers={"Location": targets[url]})
        elif url.startswith((entry, backend)):
            route.continue_()
        else:
            errors.append(url)
            route.abort()

    with serving(static) as entry:
        with serving(live_web.server_for(studio, replay_url=REPLAY)) as backend:
            targets = {LIVE + "/": backend, REPLAY: entry}
            context.route("**/*", local_only)
            page = context.new_page()
            page.goto(entry)
            for width, height in ((320, 725), (1440, 900), (390, 844)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                for control in ("#next", "#launch"):
                    box = page.locator(control).bounding_box()
                    assert box["y"] + box["height"] <= height
            assert not visits
            assert "Watch the demo" in page.inner_text("#next")
            with context.expect_page() as tab:
                page.click("#launch")
            running = tab.value
            running.wait_for_selector("#next:enabled")
            assert visits == [LIVE + "/"]
            assert running.evaluate("!window.opener")
            assert running.get_attribute("#replay", "href") == REPLAY
            with running.expect_response("**/action") as result:
                running.click("#next")
            assert result.value.status == 429
            assert 0 < int(result.value.headers["retry-after"]) <= 600
            running.wait_for_selector("#err a")
            assert "paused" in running.inner_text("#err")
            assert "min" in running.inner_text("#err")
            assert not studio.job
            assert visits == [LIVE + "/"]
        # The entire live listener is now closed. A new tab can still fetch
        # the replay, and the first tab keeps its independent controls.
        studio.close()
        with context.expect_page() as tab:
            running.click("#err a")
        replay = tab.value
        replay.wait_for_selector("#manual")
        assert replay.evaluate("!window.opener")
        assert visits == [LIVE + "/", REPLAY]
        running.click("#next")
        running.wait_for_selector("#next:text('Reconnect')")
        assert running.get_attribute("#err a", "href") == REPLAY
        page.reload()
        page.click("#next")
        assert "Pause" in page.inner_text("#tour")
        replay.click("#manual")
        assert "Teach" in replay.inner_text("#content")
        assert visits == [LIVE + "/", REPLAY] and not errors, (visits, errors)
        context.close()
    print("Two local servers passed. Explicit launch, 429, outage, fresh replay and original tab verified.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without Python optimization")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chromium)
        try:
            check(browser, args.recording, tmp)
        finally:
            browser.close()
