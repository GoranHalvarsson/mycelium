![Mycelium runs on Fly.io Sprites. The agent dies. The knowledge lives on. Qwen leaves a note on disk, a Sprite stops, and Llama reads it in a new session.](docs/handoff.gif)

**[Try it live on Fly.io](https://mycel-05-64gy.sprites.app/) · [Watch the 36-second demo](https://mycelium-handoff.vigilantbeetle512.chatgpt.site/)**

**Mycelium is a personal GitHub triage agent built on [Fly.io Sprites](SPRITES.md).** It remembers your priorities when you switch models.

The **Sprites GitHub connector** reads issues. Qwen leaves a note on the Sprite’s persistent disk. We stopped the Sprite cold, then started SmolLM2 and Llama. Both picked up the note without seeing Qwen’s chat.

[Run on Fly.io](SPRITES.md) · [Try the offline demo](#try-the-demo) · [See the results](#what-survived-a-cold-stop) · [Developer guide](GUIDE.md)

## Try the demo

[Prepare the two demo options](LAUNCH.md) to let visitors **Watch the demo** in 36 seconds or **Try it live** on Fly.io. The interactive replay can run independently even when the Sprite is offline.

[Run Live Mode on a private Fly.io Sprite](LIVE.md) to fetch open issues through the GitHub connector, end Qwen’s process and compare two new readers against the same saved rule.

On GitHub, select [living.html](mycelium/living.html) → **Download raw file**. Open it in your browser. The demo works offline with no install, account or API key.

**Would you treat a duplicate charge as urgent?** Set the priority, end Qwen’s session, then give Llama or SmolLM2 a new issue called *Two receipts for one renewal*. Click the new issue to see how it found your rule. Change your mind and watch which decision needs a second look.

The walkthrough uses fictional issues, scripted model replies and snapshots from the SQLite engine. For real model replies, [use the recorded demo guide](SHOWCASE.md) or [record a new run locally](GUIDE.md#run-the-interactive-handoff).

## What survived a cold stop?

On December 31, 2026, we ran three CPU models on one private Fly.io Sprite.

- **Read.** The agent used the [GitHub connector](https://docs.fly.io/sprites/sprites-2/connectors) to fetch public Kubernetes issues through the Sprites gateway. The app needed no GitHub token and made no writes.
- **Remember.** Qwen wrote three notes to SQLite alongside the owner’s priorities. The writer exited.
- **Restart.** We ran `fly sprites stop --cold` and confirmed the Sprite was cold. After restart, we checked the database before either reader touched it. **Its SHA-256 hash matched exactly.**

```mermaid
sequenceDiagram
    participant GH as Sprites GitHub connector
    participant Q as Qwen 2.5
    participant DB as Sprite disk (SQLite)
    participant R as Fresh readers
    GH->>Q: Three examples
    Q->>DB: Save notes alongside owner priorities
    Note over Q,R: Writer exits · Fly.io Sprite stops cold
    R->>DB: Reopen after restart
    R->>DB: Look up a different issue
    DB-->>R: Priority and handoff note
```

Each reader triaged the same three held-out issues twice, once with memory and once without. We counted how often its answer matched the saved priority.

| Reader | Without memory | With memory |
| --- | ---: | ---: |
| SmolLM2 1.7B | 2 / 3 | 3 / 3 |
| Llama 3.2 1B | 1 / 3 | 2 / 3 |
| **Total** | **3 / 6** | **5 / 6** |

Both readers changed their answer on the **same bug**. Llama still disagreed on an API issue, and Mycelium flagged it for review. Three issues demonstrate a handoff, but they cannot establish a general accuracy gain. Qwen also suggested the same first check every time, so a constant answer matched its advice just as often.

[Reproduce the experiment](SPRITES.md) · [Review the test plan](TEST-PLAN.md)

## What happens when you change your mind?

In the demo, a renewal complaint reaches a billing rule through two links. A separate documentation issue never uses that rule.

```mermaid
flowchart LR
    A["#215 · Renewal"] -->|confirmed| B["Payment retry"]
    B -->|two sources| C["Duplicate charge"]
    C --> D["Priority changed<br/>Review #215"]
    E["#216 · Setup guide"] --> F["Documentation"]
    F --> G["Unchanged"]
    classDef review fill:#39281b,stroke:#e6ad65,color:#ffdcab
    classDef current fill:#10352e,stroke:#6ad9a9,color:#adf5d6
    class D review
    class G current
```

Mycelium records the evidence behind each decision. Undo restores the previous value in a new revision. You can still see what the earlier agent knew when it acted.

The engine counts copies of one report as one vote when the importer supplies source and origin IDs. Two independent sources can still agree on the same error. A dictionary using the same filtering and traversal tied the graph in our [198-case synthetic trial](GUIDE.md#reproduce-the-local-trial).

## Run locally

Python 3.10+ with SQLite is enough for the workspace and tests. The UI binds to loopback. The GitHub experiment only reads issues. To load the sample profile in a new checkout, first copy `examples/priorities.sample.json` to `examples/priorities.json`.

```sh
python3 -m unittest -q
python3 -m mycelium ui
```

Open the [demo](http://127.0.0.1:8790/demo) or the [triage workspace](http://127.0.0.1:8790/). [Enable local models](GUIDE.md#enable-real-agents) for inference or [embed the engine](GUIDE.md#embed-the-engine) in your own agent. No hosted inference key is required.

[Contributing](CONTRIBUTING.md) · [Storage and limitations](GUIDE.md#what-the-engine-infers)
