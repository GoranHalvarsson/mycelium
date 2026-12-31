# A private GitHub handoff on Fly.io Sprites

Three local models take turns using one SQLite file. The writer suggests a first check for each topic. You supply priorities. The readers decide independently whether to follow both. The agent only reads public issues from Kubernetes through the GitHub connector. It cannot change issues, post a comment or send a submission.

## What to expect

- The live seed asks the Sprites 2 GitHub gateway for the 30 most recently updated open items for each of three labels. It skips pull requests and repeated titles or IDs. The newest usable issue is held out. The next one supplies the example for the writer. Each issue retains only the selected label. This deliberately simplifies real triage.
- Qwen2.5 3B writes three handoff notes. SmolLM2 1.7B then sees the three held-out issues twice, once without context and once with the relevant note and priority. The order alternates. No chat session survives the swap.
- The harness changes the bug priority in this experiment's database, verifies which decision went stale, then appends an undo event. The old decision still references earlier evidence. Llama 3.2 1B starts separately and repeats the paired comparisons in the opposite order.
- Replay rebuilds prompts, decisions and memory from the 15 saved responses. It checks each stage boundary and the saved database. The report shows a constant-check baseline and raw model choices including disagreements. Three issues are too few to establish general accuracy. These records test consistency and are not independently signed attestations.

## Local trial first

Use Python 3.10+ and the pinned CPU assets from [the README](README.md). Run from the repository root in Bash. If the standard model cache is present, skip the download. Each model starts a separate local llama.cpp server and exits after its stage. No hosted inference API is used.

```bash
set -eu
bash assets.sh
python3 -m unittest -q
RUN=private/archive-01
python3 -m mycelium.handoff seed "$RUN"
python3 -m mycelium.handoff read "$RUN"
python3 -m mycelium.handoff swap "$RUN"
python3 -m mycelium.handoff replay "$RUN" --html "$RUN/dashboard.html"
```

Open the HTML file locally. Choose a reader, select an issue, and step through the correction and undo. The map shows the selected revision. The cards always show the decisions as originally recorded. The dashboard makes no network requests.

The default seed uses archived issues and `examples/priorities.sample.json`. To supply personal settings, pass `--preferences examples/priorities.json` at seed time. Use NOW, NEXT or LATER for kind/bug, sig/api-machinery and lifecycle/frozen. An existing run is never overwritten. Use a new directory after an interrupted stage.

## Check the account before using a Sprite

Use the [Fly CLI](https://docs.fly.io/flyctl/) on your computer. The example uses a dedicated, existing, private Sprites 2 instance with persistent disk, Linux x86-64, Python 3.10+, Bash, coreutils, curl and tar. Allow roughly 4 GB of temporary space for CPU models. A four-CPU, 6 GB RAM Sprite is sufficient for the sequential runs. Do not stop a shared Sprite.

```bash
set -eu
fly auth login
ORG='your-personal-org'
S='your-private-sprite'
fly billing -o "$ORG" --json
fly sprites info -o "$ORG" -s "$S" --json
```

These are control-plane checks. Confirm the organization is on Free. Inspect the personal organization’s usage, its [included allowance](https://docs.fly.io/about/pricing/) and the [monthly Sprite limit](https://docs.fly.io/flyctl/cmd/fly_sprites_spend-limit). If a new Sprite is necessary, provision one only on the confirmed Free organization with `fly sprites create -o "$ORG" "$S" --no-start --skip-console --idle-timeout 60s --max-cpus 4 --max-ram-gb 6`. For an unset or higher limit use `fly sprites spend-limit set -o "$ORG" "$S" 1.00 --json` before any work. Preserve stricter limits. The guard deliberately refuses a value other than exactly 100 cents or an unknown usage estimate. Do not wake a Sprite to fill in missing data.

The [GitHub connector](https://docs.fly.io/sprites/sprites-2/connectors) must be connected and its policy must allow this Sprite to GET the Kubernetes issues path. Configure it through Fly's connector settings. This is separate from the connector used to manage the source repository. No token, private repository access or GitHub write permission is needed by the application.

Run the remaining commands from your computer. Each guarded command rechecks the Free plan, the card-backed monthly allowance with at least one dollar of estimated headroom, the organization, Sprite name, private URL and unreached 100-cent limit. A missing field stops the operation. Usage estimates can lag. Other services, storage and month boundaries can affect actual charges. The limit applies to this Sprite and cannot guarantee the final invoice. The script does not change billing.

```bash
run_checked() { python3 sprite_guard.py "$ORG" "$S" "$@"; }
run_checked check
```

## Transfer only the required files

Use a fresh destination on a stopped Sprite. Keep the same shell open. The example uses a sample profile. To use your own, copy your private priorities file instead in the second command. Do not upload a full checkout, credentials, previous results or a personal database.

```bash
umask 077
mkdir -p private
test ! -e private/profile.json
cp examples/priorities.sample.json private/profile.json
test ! -e private/handoff.zip
python3 -m zipfile -c private/handoff.zip assets.sh
python3 - <<'PY'
from zipfile import ZipFile
with ZipFile('private/handoff.zip', 'a') as z:
    for name in ('__init__.py','memory.py','agent.py','local.py','github.py','handoff.py','handoff.html.in'):
        z.write('mycelium/'+name)
    z.write('private/profile.json')
PY
run_checked push private/handoff.zip /tmp/handoff.zip
run_checked exec bash -ec 'umask 077; cd "$HOME"; mkdir handoff-01; cd handoff-01; python3 -m zipfile -e /tmp/handoff.zip .; export MYCEL_CACHE="$PWD/models"; bash assets.sh; python3 -m mycelium.handoff seed private/run --live --preferences private/profile.json'
fly sprites stop --cold -o "$ORG" "$S"
fly sprites info -o "$ORG" -s "$S" --json
```

Wait until the Sprite has stopped. Cold stop discards process memory and keeps files on persistent disk. Only the first stage calls GitHub. Missing access, missing issues and unavailable models fail the live run. The code never switches to a fixture during a live run.

```bash
run_checked exec bash -ec 'umask 077; cd "$HOME/handoff-01"; export MYCEL_CACHE="$PWD/models"; python3 -m mycelium.handoff read private/run'
run_checked exec bash -ec 'umask 077; cd "$HOME/handoff-01"; export MYCEL_CACHE="$PWD/models"; python3 -m mycelium.handoff swap private/run; python3 -m mycelium.handoff replay private/run --html private/run/dashboard.html; python3 -m zipfile -c /tmp/handoff-result.zip private/run'
test ! -e private/handoff-result.zip
run_checked pull /tmp/handoff-result.zip private/handoff-result.zip
fly sprites stop --cold -o "$ORG" "$S"
fly sprites spend-limit -o "$ORG" -s "$S" --json
```

On an interruption, stop the dedicated Sprite from the control plane. Cold storage can retain files including the models and the private profile. Remove only your own temporary files before the final stop if you no longer need them. Revoke temporary agent access after use. This leaves a separately configured GitHub connector in place.

## Recheck the downloaded run offline

```bash
mkdir private/download
python3 -m zipfile -e private/handoff-result.zip private/download
python3 -m mycelium.handoff replay private/download/run --html private/download/rebuilt.html
cmp private/download/rebuilt.html private/download/run/dashboard.html
```

The archive contains issue titles, personal preferences, model output and a plaintext database. Keep it private. Do not publish the dashboard or expose the development server. Replay checks stored prompts and responses without contacting GitHub, a Sprite or the models.
