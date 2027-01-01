# Mycelium Live Mode

Run a private demo with one writer, two interchangeable readers and one persistent memory history per browser session. **Live mode** reads open public Kubernetes issues through the Sprites GitHub connector. **Local CPU** uses archived issue inputs and runs the same models. **Replay** opens the reviewed, fictional example in a separate tab and never runs a model. A failed live call cannot switch to either archive or replay.

For a visitor-facing release, use the [independent static page and Live Mode limits](LAUNCH.md). The optional bundled replay below is useful for single-host private previews.

## Try it

1. Choose a label and a priority. Press **Fetch issues & run Qwen**. The server reads one page of open issues, skips pull requests and duplicates, reserves the newest eligible issue for the reader, and gives Qwen the second one. Only the title, number and selected label enter the demo.
2. Select **End Qwen’s session**. The server terminates the writer and waits for exit. If you leave it open, Qwen exits after 60 seconds. SQLite preserves your priority and the separate model suggestion.
3. Choose Llama 3.2 or SmolLM2. A fresh CPU process answers twice for the same held-out issue. The first call gets no saved context. The second gets the priority, first check and memo. No previous chat or response is sent. **Review** means that the proposed priority or check disagrees with memory.
4. Select **Compare with** to start the other model. Open **Inspect memory** for the issues, note, revision and file checksums. Readers verify and copy the last committed SQLite file before opening it. Every decision changes the file, so successive reader checksums can differ.
5. Correct the priority and undo it. Old decisions still refer to their earlier evidence and need review. **New handoff** starts a fresh history.

The GitHub label links the two issues to a common topic. This demonstrates transfer across models on a shared label. It does not measure discovery of hidden relationships or general triage accuracy. The reader calls have a fixed order in this demo. For an order-balanced trial and a cold restart, see [SPRITES.md](SPRITES.md).

## Local CPU test

Use the [pinned models](GUIDE.md#enable-real-agents) on Linux x86-64. The runtime binds model servers to loopback. The app needs Python 3.10+ and SQLite. Use an empty data directory. No hosted inference keys are needed.

```bash
python3 -m unittest -q
python3 -m mycelium.live_web --archive --port 8791 --data private/studio
```

Open [the local app](http://127.0.0.1:8791). To include the optional replay, append `--recording private/Mycelium-Living.html` using the [reviewed recording](SHOWCASE.md). Without it the replay link stays hidden. Archive mode refuses a Sprite origin.

## Install on a private Sprite

Use a dedicated Sprites 2 instance with no existing HTTP process, authenticated admin-only URL, persistent disk, GitHub connector for read access to public Kubernetes issues, four CPUs and 6 GB RAM. Keep the private service separate from any personal workspace. Do not use this private preview as a public endpoint.

Follow [account setup and billing verification](SPRITES.md#check-the-account-before-using-a-sprite) first. Use an existing Sprite. Set the expected cap to match your approved setting. The default is 100 cents. An explicit `--limit-cents 400` accepts exactly four dollars with an admin-only URL and enough estimated free credit for the unused portion. The guard checks the current cap without changing it. Never raise a cap just to pass a check.

```bash
set -eu
umask 077
ORG=your-personal-org
S=your-private-sprite
CAP=100
run_checked() { python3 sprite_guard.py --limit-cents "$CAP" "$ORG" "$S" "$@"; }
run_checked check
fly sprites info -o "$ORG" -s "$S" --json
fly sprites services status http -o "$ORG" -s "$S" --json
```

Confirm the default HTTP slot has authenticated exposure, no grants and no process. Stop here if it is in use. Copy the exact HTTPS URL from Sprite info without the trailing slash. The commands below assume the normal Sprite home directory is `/home/sprite`. Use a new directory and an unused package name.

```bash
ORIGIN=https://your-private-host.sprites.app
DEST=/home/sprite/mycelium-live-05
mkdir -p private
digest=$(python3 live_bundle.py private/live.zip)
run_checked push private/live.zip "/tmp/live-$digest.zip"
run_checked exec bash -ec '
  umask 077
  mkdir "$1"
  mkdir "$1/release"
  cd "$1/release"
  src=/tmp/live-$2.zip
  test -f "$src" && test ! -L "$src"
  if test -r "$src"; then cat "$src" > uploaded.zip; else sudo -n cat "$src" > uploaded.zip; fi
  echo "$2  uploaded.zip" | sha256sum --check -
  python3 -m zipfile -e uploaded.zip .
  rm uploaded.zip
  rm -f "$src" 2>/dev/null || sudo -n rm -f "$src"
  python3 -c "from mycelium.github import gateway; gateway()"
' bash "$DEST" "$digest"
run_checked stream bash -ec 'cd "$1/release"; export MYCEL_CACHE="$1/models"; bash assets.sh' bash "$DEST"
run_checked check
fly sprites services register -o "$ORG" -s "$S" http --port 8080 --protocol http \
  --cwd "$DEST/release" --env "MYCEL_CACHE=$DEST/models" --restart on-failure \
  -- python3 -m mycelium.live_web --port 8080 --origin "$ORIGIN" --data "$DEST/state"
fly sprites services status http -o "$ORG" -s "$S" --json
fly sprites info -o "$ORG" -s "$S" --json
```

To add **Replay**, pass `--recording private/Mycelium-Living.html` to the bundle command and append `--recording "$DEST/release/replay.html"` to the service command. The package uses an explicit allowlist. It omits the repository history, model weights, GitHub credentials, issue archives, personal settings and databases.

Confirm the service remains authenticated and the URL is private. A request without credentials using `Accept: application/json` should return HTTP 401. Open the URL as the signed-in Fly organization administrator. A browser without an existing demo cookie starts empty. To verify persistence on a dedicated test Sprite, end Qwen, record the writer checksum in **Inspect memory** and close the inspector. Use the same terminal for the control-plane checks.

```bash
fly sprites stop --cold -o "$ORG" -s "$S"
fly sprites info -o "$ORG" -s "$S" --json
run_checked check
```

Wait for the cold state before reloading the same tab. Choose a reader. Its reopened checksum must equal the recorded writer checksum. This comparison checks the saved file, not the quality of the answer.

Before ending the operator session check the latest spend estimate, then use `fly auth logout` for temporary CLI access. Keep the GitHub connector in place.

## Cost and data boundaries

- A page load does not start inference. One model runs at a time. The server allows 12 writer attempts and 24 reader attempts total per UTC day. Failed model and connector attempts also count. A daily application limit still allows the optional replay. A stopped Sprite cannot serve its bundled replay. The independent static page stays available.
- The Fly guard runs on the operator’s machine before deployment commands. It never gives the web service a Fly administration credential. Fly enforces its separate monthly Sprite limit. Estimates may lag and other services share the account allowance. A cap cannot guarantee availability or a zero invoice.
- A signed host-only HttpOnly cookie keeps each browser’s handoff separate for 24 hours. Clearing it disconnects the browser from the saved handoff. Disk snapshots and usage counters remain on the private Sprite after a restart. Starting a new handoff detaches the old view and does not erase previous files. Budget for persistent model storage. Keep the private preview separate from visitor data. The [full limits](LAUNCH.md#live-limits) cover each session, rolling starts and HTTP traffic.
