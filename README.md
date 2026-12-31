# Mycelium

Mycelium is a local memory engine for interchangeable language-model agents. It comes with a small issue-triage app. One agent can leave a handoff, exit, and hand control to an agent with different weights. SQLite holds the facts, evidence, suggestions and revision history. The models share no chat session.

The core runs on the Python standard library. The included inference adapter starts a CPU-only llama.cpp server on loopback for each agent session. There is no hosted model fallback, GitHub write capability, auto-submission or deployment.

## Replay a handoff or run it on a Sprite

Follow [the three-model walkthrough](SPRITES.md) for a local replay or a private Fly.io Sprite with the GitHub connector. The live path reads public Kubernetes issues, persists the writer’s notes across a cold stop and compares two readers with and without memory. The offline dashboard includes disagreements and the effect of correcting a priority. The host guard requires the Free plan and a private Sprite with an active $1 monthly limit before work.

## Start the workspace

Use Python 3.10+ and SQLite. The included installer targets Linux x86-64, also available through WSL2. Execute commands from the extracted project root. For a clean Git checkout, create your own private preferences file from the example. The personal archive already includes one.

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
