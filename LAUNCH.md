# Mycelium demo release

Use the static page as the entry point. **Watch the demo** plays the 36-second local recording and lets visitors explore all 12 branches. The issue is fictional and the model responses are real. **Try it live** opens the Sprite in another tab. The browser only contacts Live Mode after that click. Live Mode reads public Kubernetes issues through the GitHub connector. It never substitutes a saved answer.

Keep the static file on a different HTTPS service from the Sprite. If the Sprite stops, a visitor can still load the entry page from scratch, play it, change a priority and inspect memory. A link directly to the Sprite cannot offer this guarantee.

## Prepare privately

Start from the repository root with Python 3.10+ and the [reviewed recording](SHOWCASE.md). Use a new output directory. Set `LIVE` to the exact HTTPS host accepted by Live Mode. These example addresses are placeholders.

```sh
umask 077
LIVE=https://your-demo.sprites.app
REPLAY=https://demo.example.org/mycelium/
TRACE=private/Mycelium-Living.html
mkdir -p private
python3 -m mycelium.showcase "$TRACE" --output dist/entry --live-origin "$LIVE"
python3 live_bundle.py private/live-release.zip
python3 -m unittest -q
```

Open `dist/entry/index.html` in a browser. It contains the pinned trace, the interface and the configured destination. It contains no session cookie or access grant. The link still requires admin sign-in while the Sprite is private. Omit `--live-origin` to produce a replay-only page for maintenance.

The following optional checks use [Playwright and Chromium](SHOWCASE.md#verify). Both are local. The first runs offline with the configured destination inert. The second routes the two test names to separate loopback servers, forces a 429, stops the live listener and checks that both tabs can open the replay. Neither test runs a model.

```sh
python3 -m tests.check_showcase "$TRACE" --live-origin "$LIVE"
python3 -m tests.check_entry "$TRACE"
```

## Wire the services

1. Keep the candidate private until release is authorized. Stage **only** `dist/entry/index.html` as the index on the independent static host. Preserve the file bytes. Rewriting the inline script breaks its content security policy. Use HTTPS and disable analytics or script injection. Never serve the project root, Live Mode bundle, databases or source recording directory.
2. Follow the [private Sprite checks](LIVE.md#install-on-a-private-sprite) before any remote workload. Check the Free plan, approved monthly limit, remaining headroom, admin-only access, read-only connector and service slot. Keep an existing service in place until an explicit upgrade. Use the existing model cache and a separate demo data directory with no personal history. Keep that directory across redeployments so counters survive.
3. For the new release, use the bundle built without a recording. The following is the service command inside the release directory, with the three variables expanded by the operator. Supply a controlled HTTPS replay URL with no credentials, query or fragment. Do not combine `--replay-url` and `--recording`.

```sh
python3 -m mycelium.live_web --port 8080 --origin "$LIVE" \
  --data "$DEST/demo-state" --replay-url "$REPLAY"
```

4. While still private, check the Replay link, a complete handoff, the reopened checksum, correction and undo. Confirm the anonymous Sprite request is refused. Confirm the two buttons still work on a phone. Opening Live Mode on a stopped Sprite may wake it even if no model starts.
5. Publication is a separate decision. The eventual demo link should be the independent site. Check both destinations from a signed-out browser at launch. Keep the repository, static host and Sprite access settings independent. No build or test here changes any of them.

For rollback, restrict Live Mode to admins first. The same static address can serve a replay-only build. Preserve the usage ledger and original release. Stop the new process before switching versions. Remove temporary operator credentials after the rehearsal.

## Live limits

| Resource | Per signed session | Shared by the Sprite |
| --- | --- | --- |
| New handoffs, including GitHub fetch and Qwen | 2 per UTC day | 2 per rolling 10 minutes and 12 per UTC day |
| Reader attempts, each with a cold and a warm answer | 4 per UTC day | 24 per UTC day |
| GET and HEAD | 20 per 10 seconds | 120 per 10 seconds |
| Validly framed action requests | 12 per minute | 60 per minute |

There is one service process, one active model and a maximum of 32 HTTP workers. Excess connections may close before a response. Qwen exits after 60 seconds of idle time. Readers can finish a handoff while new starts are paused. An accepted model attempt is charged before the GitHub or model call, including failures. Busy, stale and invalid actions consume no model budget. Stop, reset, correction and undo use no inference.

The service returns HTTP 429 and `Retry-After` in seconds for rate limits, 409 while busy and 503 if it cannot verify the ledger. The browser offers Replay and never resubmits an inference automatically. The rolling start window and daily model budgets live in SQLite and survive a restart. Short HTTP windows reset when the process restarts. Earlier daily calls on the same ledger still count.

Sessions use 24-hour signed, host-only, HttpOnly cookies with Secure on the Sprite. Unsigned cookies from older versions start fresh. The app ignores forwarded client addresses. A new browser or a cleared cookie gets a new session, so the shared limits are the backstop. This does not prevent distributed traffic from keeping a Sprite awake. Monitor the separate Fly spending limit and shared account allowance. Restrict Live Mode if needed and leave the static page up.

A live handoff stores public issue details, selected priorities, model output and snapshots in the demo data directory. Session expiry ends browser access. Disk files remain until the operator retires the demo data. Never use a personal database or put the signing key, runtime cache or demo state on the static host.
