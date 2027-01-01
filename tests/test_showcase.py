"""Public fixtures test the exporter. Use check_showcase for the private replay."""
from base64 import b64encode
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from mycelium import living, showcase


class ShowcaseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "source.html"
        self.out = self.root / "export"
        # Test-only pin and minimal fixture. No actual model output in Git.
        self.payload = b'{"mode":"recorded"}'
        self.source.write_bytes(b"<script>untrusted()</script>" + showcase.MARKER +
                                self.payload + b"</script>private-tail")
        self.pin = patch.object(showcase, "TRACE_SHA256", sha256(self.payload).hexdigest())

    def test_only_approved_data_is_rebuilt_with_a_trusted_script(self):
        with self.pin, patch.object(living, "serve", side_effect=AssertionError):
            page = showcase.export(self.source, self.out)
            self.assertEqual(list(self.out.iterdir()), [self.out / "index.html"])
            self.assertEqual(showcase.build_page(page), page.read_bytes())
        html = page.read_text(encoding="utf-8")
        self.assertIn('data-showcase', html)
        self.assertNotIn("untrusted()", html)
        self.assertNotIn("private-tail", html)
        self.assertNotIn("script-src 'unsafe-inline'", html)
        self.assertIn("default-src 'none'", html)
        self.assertIn("connect-src 'none'", html)
        self.assertEqual(html.count("<script>"), 1)
        script = html.split("<script>")[1].split("</script>")[0]
        digest = b64encode(sha256(script.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{digest}'", html)

    def test_independent_landing_keeps_the_sprite_inert_until_click(self):
        origin = "https://demo.sprites.app"
        with self.pin:
            page = showcase.export(self.source, self.out, origin)
            html = page.read_text(encoding="utf-8")
            self.assertEqual(html.count(origin), 1)
            self.assertIn(f'data-origin="{origin}"', html)
            self.assertIn("connect-src 'none'", html)
            self.assertIn("noopener,noreferrer", html)
            self.assertEqual(showcase.build_page(page, origin), page.read_bytes())
            self.assertNotIn(origin.encode(), showcase.build_page(page))
            for invalid in ("http://demo.sprites.app", origin + ".other.tld", origin + "/x",
                            origin + "#token", origin + "/?token=test", origin + '"', origin + ":8080",
                            "https://user@demo.sprites.app", "https://x-.sprites.app", ""):
                with self.assertRaises(ValueError):
                    showcase.build_page(self.source, invalid)

    def test_production_pin_rejects_scripted_or_unreviewed_content(self):
        for source in (living.TEMPLATE, self.source):
            with self.assertRaises(ValueError):
                showcase.export(source, self.out)
            self.assertFalse(self.out.exists())

    def test_scripted_mode_is_rejected_even_with_an_incorrect_pin(self):
        raw = living.TEMPLATE.read_bytes().partition(showcase.MARKER)[2].partition(b"</script>")[0]
        with patch.object(showcase, "TRACE_SHA256", sha256(raw).hexdigest()):
            with self.assertRaisesRegex(ValueError, "model recording"):
                showcase.recorded_trace(living.TEMPLATE)

    def test_no_partial_exports_for_malformed_or_modified_recordings(self):
        original = self.source.read_bytes()
        with self.pin:
            for modified in (original + original, original + b"x" * showcase.MAX_SIZE,
                             original.split(showcase.MARKER)[0], original.rsplit(b"</script>", 1)[0],
                             original.replace(b"}", b',"profile":"private"}')):
                self.source.write_bytes(modified)
                with self.assertRaises(ValueError):
                    showcase.export(self.source, self.out)
                self.assertFalse(self.out.exists())

    def test_never_mix_with_existing_directory(self):
        self.out.mkdir()
        existing = self.out / "index.html"
        existing.write_bytes(b"keep")
        with self.pin, self.assertRaises(FileExistsError):
            showcase.export(self.source, self.out)
        self.assertEqual(existing.read_bytes(), b"keep")

    def test_loopback_preview_only_serves_the_in_memory_page(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), showcase.Preview) as server:
            server.page = b"demo"
            thread = Thread(target=server.serve_forever, args=(.02,), daemon=True)
            thread.start()
            try:
                def request(method, path, status, **headers):
                    client = HTTPConnection(*server.server_address, timeout=3)
                    try:
                        client.request(method, path, headers=headers)
                        response = client.getresponse()
                        self.assertEqual(response.status, status)
                        body = response.read()
                        if status == 200:
                            self.assertEqual(response.getheader("Cache-Control"), "no-store")
                            self.assertEqual(response.getheader("Content-Length"), "4")
                            self.assertEqual(response.getheader("Content-Security-Policy"),
                                             "frame-ancestors 'none'")
                            self.assertEqual(body, b"" if method == "HEAD" else server.page)
                    finally:
                        client.close()

                for path in ("/", "/index.html"):
                    request("GET", path, 200)
                    request("HEAD", path, 200)
                for path in ("/api", "/demo", "/?q=1", "/../private/memory.sqlite", "/.git/config"):
                    request("GET", path, 404)
                request("POST", "/", 501)
                request("GET", "/", 403, Host="other.example")
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
