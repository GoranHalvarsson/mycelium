"""Optional Chromium end-to-end checks for the reviewed recording. See SHOWCASE.md."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from mycelium import showcase


def check_paths(page, trace):
    count = 0

    def choose(field, key):
        page.click(f'#content [data-field="{field}"][data-key="{key}"]')

    def check_step(number):
        assert page.inner_text("#counter").endswith(f"0{number} / 06")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    for priority, case in trace["cases"].items():
        for name, result in case["readers"].items():
            for new_priority, change in result["changes"].items():
                page.click("#manual")
                check_step(1)
                choose("q", priority)
                page.click("#next")
                check_step(2)
                assert case["note"]["memo"] in page.inner_text("#content")
                assert page.inner_text("#revision").endswith(str(case["saved"]["rev"]))
                page.click("#next")
                check_step(3)
                choose("reader", name)
                page.click("#next")
                check_step(4)
                for i, key in enumerate(("cold", "shared")):
                    card = page.locator(".pair .note").nth(i)
                    assert card.locator("strong").inner_text() == result[key]["queue"]
                    assert card.locator("small").inner_text() == result[key]["check"]
                assert page.is_visible(".pair." + result["status"])
                page.click("#readers [data-reader]")
                detail = page.inner_text("#bodytext")
                assert " → ".join(result["path"]) in detail
                assert case["note"]["memo"] in detail
                page.keyboard.press("Escape")
                choose("newQ", new_priority)
                page.click("#next")
                for step, action in ((5, "changed"), (6, "restored")):
                    check_step(step)
                    saved = change[action]
                    assert saved["stale"] == ["215"]
                    rows = page.locator("#content .detail b").all_inner_texts()
                    assert rows[-2:] == ["Review", "Unchanged"]
                    assert rows[0] == (priority + " → " if step == 5 else "") + saved["priority"]
                    assert page.inner_text("#revision").endswith(str(saved["rev"]))
                    page.click("#next")
                assert page.is_visible("#manual")
                assert page.inner_text("#content .bet") == priority
                for reader, replies in case["readers"].items():
                    row = page.locator(f'#content tr:has([data-reader="{reader}"])')
                    assert row.locator("td").all_inner_texts() == [
                        replies["cold"]["queue"], replies["shared"]["queue"]]
                count += 1
    assert count == 12
    print(f"Verified {count} recorded branches with corrections and undo.", flush=True)


def check_controls(page):
    page.click("#restart")
    page.click("#next")
    assert "Pause" in page.inner_text("#tour")
    page.click("#evidence")
    assert "Separate Fly.io Sprite run" in page.text_content("#bodytext")
    page.click("#close")
    assert "Play" in page.inner_text("#tour")
    page.click("#tour")
    page.click("#tour")
    page.click("#back")
    page.click("#content [data-reader=smollm2]")
    assert "Review" in page.inner_text("#bodytext")
    page.keyboard.press("Escape")
    page.click("#manual")
    for _ in range(3):
        page.click("#next")
    page.click("#readers [data-field=reader]")
    assert "SmolLM2" in page.inner_text("#content")
    assert page.is_visible(".pair.review")
    assert page.evaluate("document.activeElement.matches('#readers [data-field=reader]')")
    assert not page.evaluate("window.storageAccess")
    page.reload()
    assert page.is_visible("#manual")
    assert not page.evaluate("window.storageAccess")
    for node in page.locator(".node").all():
        node.click()
        assert page.is_visible("dialog")
        page.keyboard.press("Escape")
    page.click('[aria-label*="New issue"]')
    page.click('#bodytext [data-reader="llama32"]')
    assert page.inner_text("#modalHeading") == "Llama 3.2"
    page.click("#close")


def main():
    if not __debug__:
        raise RuntimeError("Run the browser checks without Python optimization")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("--chromium", help="Path to an existing Chromium executable")
    parser.add_argument("--live-origin", help="Also test the two-option landing page offline")
    args = parser.parse_args()
    trace = showcase.recorded_trace(args.recording)
    errors = []
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        page_url = showcase.export(args.recording, Path(tmp) / "demo", args.live_origin).as_uri()
        browser = pw.chromium.launch(executable_path=args.chromium)
        page = browser.new_page(viewport={"width": 390, "height": 844},
                                offline=True, reduced_motion="reduce")
        page.set_default_timeout(5000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("request", lambda r: errors.append(r.url) if r.url != page_url else None)
        page.add_init_script("""Object.defineProperty(window, 'localStorage', {
            get() { window.storageAccess = true; throw Error('Storage disabled') }
        })""")
        page.goto(page_url)
        check_controls(page)
        check_paths(page, trace)
        assert not page.evaluate("window.storageAccess")
        page.set_viewport_size({"width": 1440, "height": 900})
        page.click("#flyproof")
        assert "GitHub connector" in page.inner_text("#bodytext")
        page.click("#close")
        page.click("#next")
        for number in range(1, 7):
            page.wait_for_function("s => document.querySelector('#counter').textContent === s",
                                   arg=f"Step 0{number} / 06", timeout=10000)
        page.wait_for_selector("#manual", timeout=10000)
        assert not page.evaluate("window.storageAccess")
        browser.close()
    assert not errors, errors
    print("Desktop tour and mobile controls passed offline. No external requests or script errors.")


if __name__ == "__main__":
    main()
