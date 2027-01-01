"""Build or preview a read-only, one-file replay from the reviewed local recording."""
import argparse
from base64 import b64encode
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re

from .living import render

# Pin the small, reviewed JSON payload, not the surrounding page. No HTML,
# arbitrary model output, private profile or browser state comes from the source.
TRACE_SHA256 = "2ec439f1368d9f1531dfb0bab8789c5ab071f9c6bcd1e68c988be5c2487e03e7"
MARKER = b'<script id="trace" type="application/json">'
MAX_SIZE = 256 * 1024


def recorded_trace(source):
    with Path(source).open("rb") as handle:
        raw = handle.read(MAX_SIZE + 1)
    if len(raw) > MAX_SIZE or raw.count(MARKER) != 1:
        raise ValueError("Expected a single, small Mycelium replay")
    payload, end, _ = raw.partition(MARKER)[2].partition(b"</script>")
    if not end or sha256(payload).hexdigest() != TRACE_SHA256:
        raise ValueError("Recording differs from the reviewed fictional example")
    trace = json.loads(payload)
    if trace.get("mode") != "recorded":
        raise ValueError("A model recording is required")
    return trace


def sprite_origin(origin):
    if not re.fullmatch(r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.sprites\.app", origin):
        raise ValueError("Supply the exact HTTPS Sprite origin without a trailing slash")
    return origin


def build_page(source, live_origin=None):
    html = render(recorded_trace(source))
    root = '<html lang="en">'
    if html.count(root) != 1 or html.count("<script>") != 1:
        raise ValueError("Unexpected demo template")
    html = html.replace(root, '<html lang="en" data-showcase>')
    if live_origin is not None:
        # Keep the destination inert until a deliberate click. No wake-up
        # probes, embedded frames, speculative navigation or referrer.
        slot = "<!--LIVE-OPTION-->"
        if html.count(slot) != 1 or html.count("<!--LIVE-HINT-->") != 1:
            raise ValueError("Missing live option")
        html = html.replace(slot, f'<button id="launch" data-origin="{sprite_origin(live_origin)}" '
                            'aria-describedby="launchHint">Try it live '
                            '<svg viewBox="0 0 24 24" aria-hidden="true">'
                            '<path d="M5 19 19 5M5 5h14v14"/></svg></button>')
        html = html.replace("<!--LIVE-HINT-->", '<div id="launchHint">Live opens a new tab with '
                            'real Kubernetes issues and models on a Fly.io Sprite.</div>')
        html = html.replace('<head>', '<head>\n<meta name="referrer" content="no-referrer">')
    # Only the trusted template's executable script can run. Keep styles inline
    # for the responsive canvas and node positions. No requests are needed.
    js = html.split("<script>")[1].split("</script>")[0]
    digest = b64encode(sha256(js.encode()).digest()).decode("ascii")
    old = "script-src 'unsafe-inline';"
    if html.count(old) != 1:
        raise ValueError("Unexpected script policy")
    return html.replace(old, f"script-src 'sha256-{digest}'; connect-src 'none';").encode()


def export(source, directory, live_origin=None):
    page = build_page(source, live_origin)
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    target = directory / "index.html"
    with target.open("xb") as handle:
        handle.write(page)
    return target


class Preview(BaseHTTPRequestHandler):
    """Serve the assembled bytes only. No file lookup, access logs or agent API."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            return self.send_error(403)
        if self.path not in ("/", "/index.html"):
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(self.server.page)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(self.server.page)

    do_HEAD = do_GET


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path, help="Reviewed recorded HTML or previous showcase")
    parser.add_argument("--live-origin", help="Offer an optional Live Mode button for this HTTPS Sprite")
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--output", type=Path, help="Fresh directory for index.html")
    choice.add_argument("--preview", action="store_true", help="Open a loopback-only server")
    args = parser.parse_args()
    try:
        if args.preview:
            page = build_page(args.recording, args.live_origin)
            with ThreadingHTTPServer(("127.0.0.1", 0), Preview) as server:
                server.page = page
                print(f"http://127.0.0.1:{server.server_port}/  ·  Ctrl+C to stop", flush=True)
                server.serve_forever()
        else:
            print(export(args.recording, args.output, args.live_origin))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
