"""Reproducible, three-process handoff. Run one stage per invocation."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from .agent import Agent
from .github import TOPICS, REPO, digest, snapshot
from .local import NAMES, serve, verify
from .memory import Memory, QUEUES, compact

ROOT = Path(__file__).resolve().parents[1]
STAGES = {"seed": "qwen25", "read": "smollm2", "swap": "llama32"}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    with path.open("x", encoding="utf-8") as handle:
        handle.write(compact(data) + "\n")


def ledger(db):
    events = [{k: v for k, v in e.items() if k != "ts"} for e in db.history()]
    choices = [{k: v for k, v in d.items() if k != "ts"} for d in db.decisions()]
    return digest([events, choices])


def perform(stage, db, source, priorities, infer):
    agent = Agent(db, NAMES[STAGES[stage]], infer)
    groups = source["groups"]
    if stage == "seed":
        for tag in TOPICS:
            db.teach(tag, priorities[tag])
        notes = [agent.handoff(group["example"]) for group in groups]
        return dict(notes=notes, revision=db.graph().rev)
    rows = []
    for i, group in enumerate(groups):
        # Both inputs have the same issue. Alternate order within and across models.
        row = {}
        cold_first = (i % 2 == 0) == (stage == "read")
        for cold in (cold_first, not cold_first):
            result = agent.triage(group["issue"], cold=cold)
            row["cold" if cold else "shared"] = result
        rows.append(row)
    result = dict(rows=rows, revision=db.graph().rev)
    if stage == "read":
        # Restrict the intervention to this run's disposable database.
        topic = TOPICS[0]
        before = db.graph()
        initial = before.recall(topic)["value"]
        changed = "LATER" if initial != "LATER" else "NOW"
        event = db.teach(topic, changed)
        require(event > before.rev, "No new correction event")
        affected = [d["id"] for d in db.decisions() if d["stale"]]
        restored = db.undo(event)
        require(db.graph().recall(topic)["value"] == initial, "Failed to restore priority")
        require(affected == [rows[0]["shared"]["id"]], "Unexpected correction scope")
        result["correction"] = dict(topic=topic, before=initial, temporary=changed, event=event,
                                    affected=affected, undo=restored, restored=initial)
    return result


def metadata(folder):
    source, priorities = load(folder / "source.json"), load(folder / "preferences.json")
    require(source["repository"] == REPO and source["source"] in ("archive", "sprite-github"),
            "Unexpected issue source")
    require(source["sha256"] == digest(source["groups"]), "Issue snapshot changed")
    require(len(source["groups"]) == len(TOPICS), "Wrong group count")
    ids = set()
    for tag, group in zip(TOPICS, source["groups"]):
        require(priorities.get(tag) in QUEUES, f"Missing priority for {tag}")
        for key in ("example", "issue"):
            item = group[key]
            require(item["labels"] == [tag] and item["number"] not in ids, "Invalid split")
            ids.add(item["number"])
    return source, priorities


def run(stage, folder, *, live=False, preferences=None):
    model = STAGES[stage]
    model_hash = verify(model)
    if stage == "seed":
        if folder.exists():
            raise FileExistsError("Choose a fresh run directory")
        settings = load(preferences or ROOT / "examples/priorities.sample.json")
        priorities = {tag: settings.get(tag) for tag in TOPICS}
        require(all(q in QUEUES for q in priorities.values()), "Missing or invalid priority")
        source = snapshot(live, ROOT / "examples")
        folder.mkdir(parents=True, mode=0o700)
        save(folder / "source.json", source)
        save(folder / "preferences.json", priorities)
    source, priorities = metadata(folder)
    stage_file = folder / (stage + ".json")
    require(not stage_file.exists(), "Stage already completed")
    inputs = digest([source, priorities])
    if stage != "seed":
        require((folder / "memory.sqlite3").is_file(), "Missing writer database")
        prior = load(folder / ("seed.json" if stage == "read" else "read.json"))
        require(prior["inputs"] == inputs, "Inputs changed between stages")
    db = Memory(folder / "memory.sqlite3")
    initial = ledger(db)
    if stage != "seed":
        require(initial == prior["after"], "Ledger changed between stages. Start a fresh run.")
    calls = []
    with serve(model) as generate:
        def inference(prompt):
            response = generate(prompt)
            calls.append(dict(prompt=prompt, response=response))
            return response
        output = perform(stage, db, source, priorities, inference)
    # This file appears only after the inference server has exited.
    save(stage_file, dict(model=model, model_sha256=model_hash, process=os.getpid(),
                          inputs=inputs, before=initial, after=ledger(db), calls=calls, output=output))
    print(stage, source["source"], model, len(calls), "calls, revision", db.graph().rev, flush=True)


def replay(folder):
    """Reconstruct each prompt and decision without network or model binaries."""
    source, priorities = metadata(folder)
    expected = {p[1]: p[2] for line in (ROOT / "assets.sh").read_text().splitlines()
                if (p := line.split()) and len(p) == 4 and p[0] == "fetch_asset"}
    stages = {}
    with tempfile.TemporaryDirectory() as tmp:
        db = Memory(Path(tmp) / "replay.sqlite3")
        for stage, name in STAGES.items():
            packet = load(folder / (stage + ".json"))
            require(packet["model"] == name and packet["model_sha256"] == expected[name + ".gguf"],
                    "Model record changed")
            require(packet["before"] == ledger(db) and packet["inputs"] == digest([source, priorities]),
                    "Changed input or broken stage boundary")
            calls = iter(packet["calls"])

            def recorded(prompt):
                entry = next(calls, None)
                require(entry and digest(entry["prompt"]) == digest(prompt), "Prompt mismatch")
                answer = entry["response"]
                require(answer["usage"]["completion_tokens"] > 0, "Empty generation")
                return answer

            output = perform(stage, db, source, priorities, recorded)
            require(next(calls, None) is None and output == packet["output"], "Decision mismatch")
            require(ledger(db) == packet["after"], "Ledger mismatch")
            stages[stage] = dict(output=output, model=NAMES[name], calls=len(packet["calls"]))
        require((folder / "memory.sqlite3").is_file(), "Run database missing")
        # Work on a copy so viewing cannot modify the evidence.
        copy = Path(tmp) / "saved.sqlite3"
        copy.write_bytes((folder / "memory.sqlite3").read_bytes())
        require(ledger(Memory(copy)) == ledger(db), "Saved database differs from replay")
    return dict(source=source, priorities=priorities, stages=stages)


def dashboard(data):
    template = Path(__file__).with_name("handoff.html.in").read_text(encoding="utf-8")
    return template.replace("@@RUN@@", compact(data).replace("<", r"\u003c"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=[*STAGES, "replay"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--live", action="store_true", help="Seed only. Require the Sprite GitHub gateway")
    parser.add_argument("--preferences", type=Path, help="Seed only. Defaults to the example profile")
    parser.add_argument("--html", type=Path, help="Replay only. Write an offline dashboard")
    args = parser.parse_args()
    os.umask(0o077)
    if args.stage != "seed" and (args.live or args.preferences):
        parser.error("Use --live and --preferences only when seeding")
    if args.stage == "replay":
        data = replay(args.folder)
        if args.html:
            with args.html.open("x", encoding="utf-8") as out:
                out.write(dashboard(data))
        print("Replayed", sum(r["calls"] for r in data["stages"].values()), "calls from",
              data["source"]["source"], data["source"]["sha256"])
    elif args.html:
        parser.error("Use --html only with replay")
    else:
        run(args.stage, args.folder, live=args.live, preferences=args.preferences)


if __name__ == "__main__":
    main()
