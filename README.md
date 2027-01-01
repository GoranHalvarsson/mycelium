> **What if you could switch from ChatGPT to Claude, from Claude to Qwen, or to an AI that hasn't even been invented yet, without losing everything you've taught your assistant?**

![Mycelium runs on Fly.io Sprites. The agent dies. The knowledge lives on. Qwen leaves a note on disk, a Sprite stops, and Llama reads it in a new session.](docs/handoff.gif)

**[Watch the film (42s)](https://github.com/GoranHalvarsson/mycelium/releases/tag/demo-film) · [Try it live on Fly.io](https://mycel-05-64gy.sprites.app/) · [Interactive replay (36s)](https://mycelium-handoff.vigilantbeetle512.chatgpt.site/)**

**Mycelium is a personal GitHub agent that remembers your priorities when you switch AI models.** It runs on [Fly.io Sprites](SPRITES.md) and reads real bug reports through the Sprites GitHub connector.

## Why does this matter?

You might spend months teaching an assistant how you work, then find a better model tomorrow. You should be able to take that knowledge with you.

Say you tell your assistant, **“Bugs come first.”** Mycelium saves your rule alongside a note from that assistant. The next assistant can use both on a new problem without seeing the old conversation. You can check its answer and change the rule yourself.

Today you can try this with **Qwen, SmolLM2 and Llama**. ChatGPT and Claude are examples of the broader idea. The demo uses its own saved notes and leaves your chats untouched.

[Try the demo](#try-the-demo) · [See the results](#what-survived-a-cold-stop) · [Developer guide](GUIDE.md)

## Try the demo

[Open Live Mode](https://mycel-05-64gy.sprites.app/) in a new tab. Allow a few minutes. No sign-in or installation is required. If the demo is busy, [watch the 36-second replay](https://mycelium-handoff.vigilantbeetle512.chatgpt.site/) for a separate, recorded example.

These screenshots follow one live run on Fly.io. Your bug reports and answers may differ.

### 1. Tell Qwen what matters

Select **Bugs** and **Now**, then click **Fetch issues & run Qwen**.

Mycelium finds two open bug reports on GitHub. Qwen reads the first and leaves a note about what to check. The second report is saved for the next assistant. Nothing is posted to GitHub.

![Live Mode with Bugs and Now selected and the Fetch issues & run Qwen button ready.](docs/live/01-teach.jpg)

### 2. Stop Qwen and refresh the page

When you see **Qwen left a note**, click **End Qwen’s session**. Qwen also stops automatically after a minute.

Look for **Offline** in the network. Refresh the same tab. **Shared memory** and **NOW** should still be there, along with a different bug report.

<details>
<summary>See what stays on screen after Qwen exits</summary>

![Qwen is offline. The shared memory still connects both issues to NOW, and SmolLM2 is selected to take over.](docs/live/02-offline.jpg)

</details>

### 3. Let SmolLM2 take over

Select **SmolLM2** and click **Run SmolLM2**. It considers the second bug twice. The **Alone** column shows its first answer. **With memory** shows what it chose after seeing your priority and Qwen’s note.

In our run, SmolLM2 chose **NOW** both times. Look closer at the smaller text. After reading the note, it suggested checking for duplicates, just as Qwen had.

<details>
<summary>See SmolLM2’s two answers</summary>

![SmolLM2 changes its first check from SPEC to DUPLICATE while keeping the priority at NOW.](docs/live/03-smollm2.jpg)

</details>

### 4. Give Llama the same bug

Click **Compare with Llama 3.2**. Look at the **With memory** column.

In this example, both assistants suggested checking for duplicates. SmolLM2 followed our **NOW** rule. Llama chose **LATER**. Mycelium flagged that answer for **Review** and kept our rule intact. **Matched** means the assistant followed both the priority and the suggested first check.

![SmolLM2 shows NOW and Matched. Llama shows LATER and Review. The saved priority remains NOW.](docs/live/04-compare.jpg)

**Want to check what survived?** Open **Inspect memory**. Find **File checksum after Qwen wrote the note**. Compare that string of letters and numbers with the one under **SmolLM2**. A match means SmolLM2 opened the exact file Qwen left. Llama’s code can differ because the file now includes SmolLM2’s decision.

### 5. Change your mind

Under **Test a correction**, select **Later** and click **Change priority to LATER**. The rule changes. **Stale decisions** shows **2** because both assistants made their decisions under the earlier rule.

<details>
<summary>See the new priority and the two decisions that need another look</summary>

![Evidence changed. Current priority is LATER, both earlier decisions are marked stale and Undo correction is available.](docs/live/05-change.jpg)

</details>

### 6. Undo the change

Click **Undo correction**. Look for **Priority restored** and **NOW**. The two earlier answers stay visible and still need review. Undo restores your rule without rewriting what either assistant decided.

<details>
<summary>See the restored rule and the original answers</summary>

![Priority restored. NOW is back, both answers are still visible and the stale decision count remains two.](docs/live/06-undo.jpg)

</details>

## Other ways to try Mycelium

- **[Interactive replay](https://mycelium-handoff.vigilantbeetle512.chatgpt.site/)** uses recorded model responses to a fictional billing problem. Choose **Explore step by step** to try different priorities. [How we recorded it](SHOWCASE.md)
- **[Offline walkthrough](mycelium/living.html)** uses scripted answers. Select **Download raw file** on GitHub and open it in a browser.
- **[Run your own private Sprite](LIVE.md)** or [set up a separate replay site](LAUNCH.md).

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

In the replay, a renewal complaint reaches a billing rule through two links. A separate documentation issue never uses that rule.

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
