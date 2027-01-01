"""Single-Sprite UI. No generic filesystem, model or GitHub API."""
import argparse
from base64 import b64encode
from hashlib import sha256
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import threading
from urllib.parse import urlsplit

from . import limits, live, living, showcase
from .memory import compact

HERE = Path(__file__).parent


def external_replay(url):
    # A configured static site, never a request parameter or a Sprite alias.
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if (len(url) > 512 or not re.fullmatch(rf"https://(?:{label}\.)+[a-z]{{2,63}}"
                                          r"(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)*/?", url)
            or urlsplit(url).hostname.endswith(".sprites.app")):
        raise ValueError("Supply the independent HTTPS replay URL without credentials, query or fragment")
    return url


def replay_link(target):
    if not target:
        return ""
    return f'<a id="replay" href="{target}" target="_blank" rel="noopener noreferrer">Replay ↗︎</a>'


def page(replay_url=None):
    # Reuse the standalone replay's design and canvas, never its example
    # responses, storage logic or playback controls.
    base = living.TEMPLATE.read_text(encoding="utf-8")

    def part(start, end):
        pos = base.index(start)
        return base[pos:base.index(end, pos)]

    template = (HERE / "live.html.in").read_text(encoding="utf-8")
    return (template.replace("<!--REPLAY-->", replay_link(replay_url))
            .replace("/*THEME*/", part("*{box-sizing:", "</style>"))
            .replace("<!--BRAND-->", part('<div class="brand">', '<div class="controls">'))
            .replace("<!--SCENE-->", part('<section class="scene"', '<section class="panel"'))
            .replace("/*ICONS*/", part("const mint=", "const defaults="))
            .replace("/*CANVAS*/", part("const tau=", "function network()"))
            .encode())


class Server(ThreadingHTTPServer):
    """Bound even slow connections that have not yet sent a request."""
    def __init__(self, address, handler):
        self.slots = threading.BoundedSemaphore(32)
        self.traffic = limits.Traffic()
        super().__init__(address, handler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def send(self, code, payload, cookie=None, retry=None):
        html = isinstance(payload, bytes)
        body = payload if html else compact(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        policy = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        if html and b"<script>" in body:
            script = body.split(b"<script>", 1)[1].split(b"</script>", 1)[0]
            key = b64encode(sha256(script).digest()).decode()
            policy += f"; script-src 'sha256-{key}'; style-src 'unsafe-inline'; connect-src 'self'"
        self.send_header("Content-Security-Policy", policy)
        if retry is not None:
            self.send_header("Retry-After", str(retry))
        if cookie:
            secure = "; Secure" if self.server.origin.startswith("https:") else ""
            # A private Sprite can redirect through Fly sign-in on wake. Reuse
            # this host-only cookie for a day, including top-level return visits.
            self.send_header("Set-Cookie", f"mycel={cookie}; HttpOnly; SameSite=Lax; Max-Age={limits.SESSION_SECONDS}; Path=/{secure}")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def trusted(self):
        return self.headers.get_all("Host") == [urlsplit(self.server.origin).netloc]

    def session(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except (ValueError, CookieError):
            return None
        if "mycel" in cookies:
            return self.server.studio.budget.verify(cookies["mycel"].value)
        return None

    def rate_limited(self, exc):
        if self.path == "/":
            body = ('<!doctype html><html lang="en"><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width, initial-scale=1">'
                    '<title>Mycelium · Live Mode is busy</title><h1>Live Mode is busy.</h1>'
                    f'<p>Try again in {exc.retry} seconds.</p>{replay_link(self.server.replay_url)}</html>')
            return self.send(429, body.encode(), retry=exc.retry)
        self.send(429, {"error": str(exc)}, retry=exc.retry)

    def do_GET(self):
        if not self.trusted():
            return self.send(403, {})
        sid = self.session()
        try:
            self.server.traffic.admit("get", sid)
        except live.Limit as exc:
            return self.rate_limited(exc)
        if self.path == "/":
            return self.send(200, self.server.page)
        if self.path == "/replay" and self.server.replay:
            return self.send(200, self.server.replay)
        if self.path == "/state" and self.headers.get("X-Mycelium") == "handoff":
            # Never replace an existing session on the first redirected GET.
            # Establish a session only on a same-origin request from the page.
            new = None
            if not sid:
                sid, new = self.server.studio.budget.issue()
            return self.send(200, dict(self.server.studio.status(sid),
                                       replay=bool(self.server.replay_url)), new)
        self.send(404, {})

    do_HEAD = do_GET

    def do_POST(self):
        sid = self.session()
        if (not self.trusted() or not sid or self.path != "/action" or
                self.headers.get_all("Origin") != [self.server.origin] or
                self.headers.get("X-Mycelium") != "handoff" or
                self.headers.get_content_type() != "application/json" or
                "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1):
            return self.send(403, {})
        try:
            self.server.traffic.admit("post", sid)
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 512:
                raise ValueError
            self.server.studio.start(sid, json.loads(self.rfile.read(size)))
        except (ValueError, RecursionError):
            return self.send(400, {"error": "The handoff changed. Refresh before trying again."})
        except live.Busy:
            return self.send(409, {"error": "Another model is active."}, retry=10)
        except live.Limit as exc:
            return self.rate_limited(exc)
        except sqlite3.Error:
            return self.send(503, {"error": "Cannot verify the live allowance."}, retry=60)
        return self.send(202, {})


def server_for(studio, origin=None, port=0, recording=None, replay_url=None):
    if studio.archive:
        if origin:
            raise ValueError("Archived issues are only available on loopback")
    else:
        showcase.sprite_origin(origin or "")
    if recording is not None and replay_url is not None:
        raise ValueError("Choose either an independent replay or a bundled recording")
    replay = showcase.build_page(recording) if recording else None
    target = external_replay(replay_url) if replay_url is not None else ("/replay" if replay else None)
    html = page(target)
    server = Server(("0.0.0.0" if origin else "127.0.0.1", port), Handler)
    server.replay_url = target
    server.origin = origin or f"http://127.0.0.1:{server.server_port}"
    server.page, server.studio, server.replay = html, studio, replay
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--archive", action="store_true", help="Real models, archived issues, loopback only")
    mode.add_argument("--origin", help="Exact private Sprite origin")
    parser.add_argument("--port", type=int, default=8080)
    fallback = parser.add_mutually_exclusive_group()
    fallback.add_argument("--recording", type=Path)
    fallback.add_argument("--replay-url", help="Independent HTTPS static replay page")
    parser.add_argument("--data", type=Path, default=Path("private/studio"))
    args = parser.parse_args()
    os.umask(0o077)
    studio = live.Studio(args.data, args.archive)

    def stop(*args):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    with server_for(studio, args.origin, args.port, args.recording, args.replay_url) as server:
        print(server.origin, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            studio.close()


if __name__ == "__main__":
    main()
