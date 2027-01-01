"""Generate a portable interactive replay from isolated, fictional SQLite runs."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .agent import Agent
from .local import NAMES, serve, verify
from .memory import Memory, QUEUES, compact

TEMPLATE = Path(__file__).with_name("living.html")
TOPIC = "billing/duplicate"
EXAMPLE = dict(number=184, title="Retry charged a customer twice", labels=[TOPIC])
FOLLOWUP = dict(number=215, title="Two receipts for one renewal", labels=["support/renewal"])
CONTROL = dict(number=216, title="Update the setup guide", labels=["docs"])
READERS = ("llama32", "smollm2")


@contextmanager
def scripted(model):
    """Fixed illustrative actions. Never used as fallback for a model failure."""
    def answer(prompt):
        task = json.loads(prompt["messages"][-1]["content"])
        if model == "qwen25":
            out = dict(check="LOGS", memo="Check the payment log for two charges with the same retry key.")
        else:
            saved = task["saved"]
            out = dict(queue=saved["priority"] or "LATER", check=saved["first_check"] or "OWNER")
        return dict(model=NAMES[model], content=compact(out), stop="stop")
    yield answer


def snapshot(db):
    graph = db.graph()
    linked = graph.recall(FOLLOWUP["labels"][0])
    pending = [row["item"]["number"] for row in db.decisions() if row["stale"]]
    return dict(rev=graph.rev, priority=linked["value"], stale=pending)


def build(models=False):
    runtime = serve if models else scripted
    if models:
        for name in ("qwen25", *READERS):
            verify(name)
    data = dict(mode="recorded" if models else "scripted", example=EXAMPLE,
                followup=FOLLOWUP, control=CONTROL, cases={})
    with TemporaryDirectory() as folder:
        root = Path(folder)
        # One writer process. Each branch has its own closed, single-file database.
        with runtime("qwen25") as generate:
            for priority in QUEUES:
                db = Memory(root/priority)
                db.teach("docs", "LATER")
                db.link("support/renewal", "payment/retry")
                for source in ("checkout", "invoices"):
                    db.observe("payment/retry", TOPIC, source, source=source, origin=source+"-sample")
                db.teach(TOPIC, priority)
                note = Agent(db, NAMES["qwen25"], generate).handoff(EXAMPLE)
                data["cases"][priority] = dict(note=note, saved=snapshot(db), readers={})
        for name in READERS:
            with runtime(name) as generate:
                for priority, case in data["cases"].items():
                    path = root/(priority+name)
                    path.write_bytes((root/priority).read_bytes())
                    db = Memory(path)
                    if snapshot(db) != case["saved"]:
                        raise ValueError("Writer state changed")
                    reader = Agent(db, NAMES[name], generate)
                    cold = reader.triage(FOLLOWUP, cold=True)
                    warm = reader.triage(FOLLOWUP)
                    reader.triage(CONTROL)
                    proof = warm["context"]["proofs"][0]
                    if warm["priority"] != priority or proof["note"]["id"] != case["note"]["event"]:
                        raise ValueError("Missing handoff")
                    changes = {}
                    for other in QUEUES:
                        if other == priority:
                            continue
                        branch = root/(priority+name+other)
                        branch.write_bytes(path.read_bytes())
                        fork = Memory(branch)
                        event = fork.teach(TOPIC, other)
                        changed = snapshot(fork)
                        fork.undo(event)
                        restored = snapshot(fork)
                        if (changed["stale"] != [str(FOLLOWUP["number"])] or
                                restored["stale"] != changed["stale"] or restored["priority"] != priority):
                            raise ValueError("Unexpected correction scope")
                        changes[other] = dict(changed=changed, restored=restored)
                    case["readers"][name] = dict(cold=cold["raw"], shared=warm["raw"],
                        status=warm["status"], path=[p["topic"] for p in proof["path"]], changes=changes)
    return data


def render(data):
    template = TEMPLATE.read_text(encoding="utf-8")
    marker = '<script id="trace" type="application/json">'
    start = template.index(marker) + len(marker)
    end = template.index("</script>", start)
    return template[:start] + compact(data).replace("<", r"\u003c") + template[end:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", action="store_true", help="Run the three pinned CPU models")
    parser.add_argument("--output", type=Path, required=True, help="New HTML file")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose an unused path")
    data = build(args.models)
    with args.output.open("x", encoding="utf-8") as file:
        file.write(render(data))
    print(data["mode"], args.output)


if __name__ == "__main__":
    main()
