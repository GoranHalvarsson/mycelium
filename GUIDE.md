# Mycelium developer guide

[Project overview](README.md) · [Sprite setup](SPRITES.md) · [Test plan](TEST-PLAN.md)

Mycelium is a local memory engine for interchangeable language-model agents. It comes with a small issue-triage app. One agent can leave a handoff, exit, and hand control to an agent with different weights. SQLite holds the facts, evidence, suggestions and revision history. The models share no chat session.

The core runs on the Python standard library. The included inference adapter starts a CPU-only llama.cpp server on loopback for each agent session. There is no hosted model fallback, GitHub write capability, auto-submission or deployment.

## Run the interactive handoff

Open [living.html](mycelium/living.html) in a browser from your local checkout. On GitHub, download the raw file first. The six steps use fictional issues. No files are read from your profile. The page remembers the selected step in browser storage when available. Choose **Restart** to begin again. Click any node to inspect it. Use the pause button to stop the animation.

The included version uses scripted responses. The generator runs the actual agent and SQLite code on disposable databases for three priorities, two readers and two possible corrections per choice. It closes the writer before opening either reader, compares the reopened state and checks which decisions need review. The page then selects among these saved results. Its controls never send a command to a model process or a Sprite.

To regenerate the walkthrough or create a separate replay with real CPU inference, use a fresh output path. The second command needs the [pinned model files](#enable-real-agents). Each model runs once in its own llama.cpp process. Unavailable assets or invalid responses stop the run. The generator never substitutes scripted answers in model mode.

```sh
mkdir -p private
python3 -m mycelium.living --output private/walkthrough.html
python3 -m mycelium.living --models --output private/model-replay.html
```

The embedded data in [living.html](mycelium/living.html) must match the scripted generator. After editing a fixture, regenerate to a fresh path, review the output and copy the scripted HTML back. Never commit a personal replay. For a live source of GitHub issues use [the separate Sprite experiment](SPRITES.md).

## Watch the recorded comparison

The [one-file demo](SHOWCASE.md) opens on both readers’ answers and includes a 36-second guided replay. It uses a reviewed local recording of the fictional issues. Its controls work offline and reset on reload. The **Fly.io run** panel describes the separate live Kubernetes experiment.

## Replay a handoff or run it on a Sprite

Follow [the three-model walkthrough](SPRITES.md) for a local replay or a private Fly.io Sprite with the GitHub connector. The live path reads public Kubernetes issues, persists the writer’s notes across a cold stop and compares two readers with and without memory. The offline dashboard includes disagreements and the effect of correcting a priority. The host guard requires the Free plan and a private Sprite with an active $1 monthly limit before work.

## Start the workspace

Use Python 3.10+ and SQLite. The included installer targets Linux x86-64, also available through WSL2. Execute commands from the extracted project root. For a clean Git checkout, create your own private preferences file from the example. The sample file contains fictional preferences.

```sh
test -f examples/priorities.json || cp examples/priorities.sample.json examples/priorities.json
python3 -m unittest -v
export MYCEL_DB="$HOME/.local/share/mycelium/personal.sqlite3"
python3 -m mycelium ui
```

Open [the workspace](http://127.0.0.1:8790/) on the same machine. Select **Load example preferences and links** in a new workspace to import the six priorities and the clearly synthetic support relationships. You can also start empty and set a single priority yourself. Explore topics, set preferences and undo changes without any model files. Ctrl+C stops the workspace. Closing the browser alone leaves the local UI server running.

### Enable real agents

Use an existing Mycelium 06 or 07 model cache if available. Otherwise, in a second terminal, set the same environment variable before launching the workspace. The default cache is shown here.

```sh
export MYCEL_CACHE="$HOME/.cache/mycel-06"
bash assets.sh
```

The optional installer downloads roughly 4 GB of public model and runtime files. It checks pinned SHA-256 digests and extracts the runtime into the selected cache. It requires curl, tar and sha256sum. Review the licenses of [llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13855), [Qwen2.5 3B](https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF), [Llama 3.2 1B](https://huggingface.co/bartowski/Llama-3.2-1B-Instruct-GGUF) and [SmolLM2 1.7B](https://huggingface.co/HuggingFaceTB/SmolLM2-1.7B-Instruct-GGUF). The repository and private evidence bundle omit the weights and binaries. After setup the app uses the local files, with no paid API or Fly.io account. If using a custom cache, export its path in the process that launches the app. A model call starts a new server, so allow time for loading.

1. Choose one GitHub issue and select **Qwen2.5**. Set a priority for its label, then select **Write handoff**. A handoff is an unverified suggested first check and a short note.
2. Select **Llama 3.2** or **SmolLM2**. Choose another issue with the same label. Select **Triage issue**. The second model sees the relevant preference and note. Inspect the result and the stored preference side by side.
3. Save a correction. Dependent past suggestions are marked for review. Expand **Recent memory changes** to undo a change. Retriage explicitly to obtain a new proposal. No automatic changes are made to external systems.

The issue picker includes archived Kubernetes titles and labels from a previous read and six invented support cases. To try your own item choose **Custom issue**. Titles and labels are stored locally. The UI serves one local user and handles one inference at a time. It checks the loopback host and origin and accepts browser actions only with its custom request header. Do not expose it through a public proxy or run it on a shared untrusted machine.

## Use the command line

Here is a separate, disposable workspace for a real handoff. The first call creates the file. The database path also accepts the global flag `--db` before a subcommand.

```sh
export MYCEL_DB="$(mktemp -d)/demo.sqlite3"
python3 -m mycelium teach kind/bug NOW
python3 -m mycelium handoff --model qwen25 --title "A retry creates two invoices" --label kind/bug
python3 -m mycelium triage --model llama32 --title "The same job runs twice" --label kind/bug
python3 -m mycelium observe support/defect kind/bug ticket-1
python3 -m mycelium observe support/defect kind/bug ticket-2
python3 -m mycelium recall support/defect
python3 -m mycelium triage --model smollm2 --title "A customer received two receipts" --label support/defect
python3 -m mycelium teach kind/bug NEXT
python3 -m mycelium pending
python3 -m mycelium history
```

Use `python3 -m mycelium undo 5` to reverse event 5 if it is still the newest revision of that fact. Use `python3 -m mycelium recall kind/bug --at 2` to inspect an earlier state. For a cold inference add `--cold` to triage. Cold calls receive no graph context and do not enter the decision history.

For bulk input, supply a local JSON issue or an array of issue objects with title, labels and optional number. Labels can be strings or GitHub-style objects with a name. The included train/test object is also supported.

```sh
python3 -m mycelium triage --model llama32 --file examples/issues.json --group test --limit 3 --json
```

## Embed the engine

```python
from mycelium import Memory

memory = Memory("data/team.sqlite3")
memory.teach("refunds", "payments", field="owner")
memory.link("support/refund", "refunds")
answer = memory.graph().recall("support/refund", field="owner")
assert answer["value"] == "payments"
print(answer["path"], answer["evidence"])
```

The `Agent` object accepts a memory store, a model identifier and an inference callable. See **mycelium/agent.py** for the request and validation contract. A new local backend can supply the same callable. Only the harness can save an owner preference. A model response may create a separate note or a suggestion. The engine executes no model-proposed commands.

## What the engine infers

- A direct owner fact takes precedence. An explicit link or two distinct co-occurrence records with at least 80% agreement can connect a new topic to an existing one. The lookup follows at most four edges and detects cycles. This is a bounded association rule. It cannot infer arbitrary real-world identities.
- Reports carry source and upstream origin IDs. Repeated reports from one origin get one vote. A contradiction inside one origin blocks consensus. Verified grades update each source’s reliability with two prior successes and two prior failures. Sources below 50% are excluded. The winner needs at least 1.0 total weight and an 80% share. Report provenance is supplied by the caller and can be wrong.
- The model sees only the current issue, resolved priority, applicable first check and up to two short notes. Unfamiliar and conflicting priorities ask for input. A conflict with the selected check or queue requires review. A match indicates consistency with saved memory. It does not certify the issue or the reasoning.
- SQLite keeps a versioned event history. Decisions record the evidence they used. When history is read, the engine compares old and current evidence, including revision IDs, and marks stale decisions. Undo appends a compensating event. Reinstating an old value creates a new revision and may still flag an earlier decision for review.
- This is a small single-user engine. It rebuilds the graph from its ledger. There is no automatic trust in model outputs, model fine-tuning, large-scale graph alignment, automatic correction of arbitrary identity errors, synchronization or multi-tenant access control. The local database is plaintext. Keep it private and use separate files for unrelated projects.

## Test a model swap

Read **TEST-PLAN.md** before running. Use an unused output path. Live validation starts Qwen, Llama, SmolLM2 and then Qwen again in four separate Python processes, with a fresh llama.cpp process for each stage.

```sh
python3 -u validate.py run private/my-run
python3 validate.py replay private/my-run
```

The validator uses the six-label priorities file, the archived issue sample and the synthetic support records. It makes a temporary correction only in its own database. Replay uses recorded model responses and verifies prompts, revisions, decisions and scores with no model or network dependency. It is a consistency check. Exact generations may vary on other hardware. The wrapper fails on malformed output. Inspect errors and use another empty output path after an interrupted run.

For a delivered private archive with a **recorded** directory, use `python3 validate.py replay recorded`. Keep that directory unchanged. Use a copy of the database to explore the run in the interactive app.

```sh
mkdir -p private
cp -n recorded/memory.sqlite3 private/explore.sqlite3
python3 -m mycelium --db private/explore.sqlite3 ui
```

The Git workspace excludes personal settings, local logs, model files, run evidence, private reports and databases. There are no scheduled tasks, GitHub Actions, public endpoints or cloud resources.

## Editor workspace and offline review

Open **Mycelium.code-workspace** in VS Code to run the local workspace or unit tests from the task menu. Neither task runs automatically. On systems where your Python executable has a different name, use that executable in the terminal commands instead.

Use `python3 review.py recorded review-local.html` to rebuild the offline viewer from the bundled evidence. Counts are read from the receipts. Descriptions of the named examples and the sample size are specific to this run. Keep generated viewers private because they contain preferences and notes.

## Learn relationships from attributed observations

An importer can provide the reporting source and the original upstream record for each observation. The source and origin must come from the importer, never from instructions inside issue text. Use stable IDs. A record ID identifies one observation within a topic. Reuse it for a correction. Give independent reports different IDs.

```bash
export MYCEL_DB="$(mktemp -d)/demo.sqlite3"
python3 -m mycelium teach defect NOW
python3 -m mycelium observe ticket defect r1 --source alpha --origin original-1
python3 -m mycelium observe ticket defect r2 --source beta --origin original-1
python3 -m mycelium recall ticket
python3 -m mycelium observe ticket defect r3 --source gamma --origin original-2
python3 -m mycelium recall ticket
python3 -m mycelium grade gamma prior-case wrong
python3 -m mycelium recall ticket
```

The two copies count once. The third report resolves the link. The last command shows the link becoming ambiguous after verified feedback disqualifies gamma. Grading affects all topics for that source, including reports. Use independent ground truth for feedback. The engine cannot verify the honesty of IDs or detect independent sources making the same mistake.

For each topic with active attributed observations, the graph uses those observations alone. Legacy records without provenance keep their original behavior on other topics. Existing owner facts and confirmed links retain precedence over inferred links. Sources with historical trust below 50% are excluded before grouping. Reports connected by a shared source or origin, including indirect connections, count as one group. An internally conflicting group blocks inference. A candidate needs at least two groups and 80% of group votes. The CLI exposes the group count, excluded sources, conflict flag and event IDs in the recall path. A newly discovered common origin can invalidate a previously supported connection. This feature requires supplied provenance. The existing GitHub sampler does not infer source identities.

### Reproduce the local trial

Run `python3 -m unittest -q` and `python3 evidence_trial.py`. No model files or network are needed. The trial rotates three fictional target labels through all six permutations for each of 11 scenarios. These 198 synthetic cases test the rules, with 18 label assignments per scenario. They are not independent real-world observations. Right and wrong count resolved priorities only. An unresolved answer is counted separately.

| Method | Correct | Wrong | Abstained |
| --- | ---: | ---: | ---: |
| Exact label lookup | 0 | 0 | 198 |
| One hop by raw count | 18 | 108 | 72 |
| Up to four hops by raw count | 36 | 108 | 54 |
| One hop with filtered edges | 18 | 18 | 162 |
| Dictionary with filtered edges, up to four hops | 36 | 18 | 144 |
| Mycelium | 36 | 18 | 144 |

Both filtered dictionary controls reuse the graph's edge selection. They isolate traversal from filtering. The full dictionary matches graph retrieval in these cases. Filtering eliminated 90 wrong answers by abstaining. Two independent sources agreeing on the same error still fooled every method that accepted their evidence. This trial does not measure general accuracy.

With the CPU models already cached, run `python3 evidence_trial.py --models` for four local calls. Each reader reopens the same temporary database. It receives a two-hop ticket with a fixture note and then a separate ticket backed by copies of one report. Inspect both the raw choice and the engine status. An unresolved case must return `ask` with no suggestion, even if a model guesses a queue.
