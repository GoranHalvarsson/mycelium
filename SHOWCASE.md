# Mycelium in 36 seconds

If you have `Mycelium-Showcase.html`, open it in a browser and press **Play the handoff**. Everything works offline. Reload to reset the demo. In a source checkout, [living.html](mycelium/living.html) is the scripted walkthrough. The reviewed model recording stays outside Git.

For a page with both **Watch the demo** and **Try it live**, see the [two-service setup](LAUNCH.md). The optional Live Mode button opens a separate tab.

## What to try

1. Select **SmolLM2** on the opening screen. See its two answers, Qwen’s note and the path from a renewal issue to the duplicate-charge rule.
2. Select **Explore step by step**. Keep the priority at **Now**. Save the note, end Qwen’s session and start Llama.
3. Switch readers on the comparison screen. Both readers picked Qwen’s first check. Only one followed the urgent priority. The other answer is flagged for review.
4. Change the priority and undo it. Issue #215 still needs review because its earlier decision used the old evidence. Issue #216 never depended on the billing rule.

Opening an inspector or changing a choice pauses the guided replay. The motion control in the header toggles the network animation separately.

## What was recorded

Qwen 2.5 3B wrote advice on fictional issue #184 to SQLite. After the writer exited, Llama 3.2 1B and SmolLM2 1.7B opened independent copies of that saved state. Each reader saw fictional issue #215 with and without memory under three priorities. Each combination branches into two corrections, giving 12 paths for the same issue. The correction and undo steps replay engine snapshots. No new answer is inferred.

**Fly.io run** describes a separate [Fly.io Sprites experiment](SPRITES.md) with the GitHub connector, real Kubernetes issues and a cold restart. Its results are separate from the fictional case. Neither small example establishes a general accuracy gain.

## Rebuild or preview locally

From the repository root, use Python 3.10+ and SQLite. Place the original reviewed replay at `private/Mycelium-Living.html`, or substitute a previous `Mycelium-Showcase.html` in either command. The first command needs an unused output directory. The second prints a loopback URL and stops with Ctrl+C.

```sh
python3 -m mycelium.showcase private/Mycelium-Living.html --output dist/showcase
python3 -m mycelium.showcase private/Mycelium-Living.html --preview
```

Open `dist/showcase/index.html` directly or use the printed URL. The preview serves only the generated page from memory on 127.0.0.1. It has no workspace or model endpoints. The page has no external assets, browser storage access or API calls. Keep the project directory, raw recordings and databases private.

The exporter checks the SHA-256 digest of the embedded JSON against the reviewed example in [showcase.py](mycelium/showcase.py). It discards the original HTML and scripts. It rejects a scripted run, a changed answer or extra fields. A matching digest verifies the payload against this example. It cannot independently establish how a recording was made.

If you lack the original file, [record the example locally](GUIDE.md#run-the-interactive-handoff) with the pinned CPU models. Use that file as input. Results can vary by platform. If the digest differs, inspect the new replay privately. The exporter will stop without substituting answers.

## Verify

```sh
python3 -m unittest -q
```

The optional browser check needs Playwright for Python, Chromium and the reviewed recording. Install the test tools once in a development environment if needed. The replay itself needs none of them.

```sh
python3 -m pip install playwright
python3 -m playwright install chromium
python3 -m tests.check_showcase private/Mycelium-Living.html
```

For an existing Chromium installation, add `--chromium /path/to/chromium` to the last command. The check compares all 12 paths against the recording, exercises the full tour and fails on unexpected requests, storage access or script errors.
