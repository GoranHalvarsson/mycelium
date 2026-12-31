"""Offline relationship experiment. No personal data, GitHub or Fly connection."""
from collections import Counter, defaultdict
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse

from mycelium.memory import Memory
from mycelium.local import NAMES, serve, verify
from mycelium.agent import Agent

FACTS = {"red": "NOW", "blue": "NEXT", "green": "LATER"}


def cases(right, wrong):
    # Rows are (source, original record, proposed destination).
    good = [("a", "1", right), ("b", "2", right)]
    bad = [("c", "3", wrong), ("d", "4", wrong)]
    return {
        "no reports": [],
        "one report": good[:1],
        "independent": good,
        "split": good[:1] + bad[:1],
        "same source": [("a", "1", wrong), ("a", "2", wrong)],
        "copied report": [("a", "1", wrong), ("b", "1", wrong)],
        "prior failures": [("x", "1", wrong), ("y", "2", wrong)],
        "copied noise": good + [(s, "noise", wrong) for s in "cdefghijk"],
        "independent errors": bad,
    }


def lookup(table, edges, start, depth):
    for _ in range(depth):
        if start in table:
            return table[start]
        start = edges.get(start)
    return table.get(start)


def run():
    totals = defaultdict(Counter)
    methods = ("exact", "count", "chain", "filtered", "filtered4", "graph")
    with TemporaryDirectory() as tmp:
        db = Memory(Path(tmp)/"trial.sqlite3")
        for topic, value in FACTS.items():
            db.teach(topic, value)
        # Feedback is recorded before presenting any test alias.
        for source in ("x", "y"):
            db.grade(source, "prior", False)
        raw, filtered, tests = {}, {}, []
        def ingest(alias, rows):
            counts = Counter(target for _, _, target in rows)
            if counts:
                target, n = counts.most_common(1)[0]
                if n >= 2 and n/len(rows) >= .8:
                    raw[alias] = target
            for index, (source, origin, target) in enumerate(rows):
                db.observe(alias, target, str(index), source=source, origin=alias+"."+origin)

        for p, order in enumerate(permutations(FACTS)):
            for i, correct in enumerate(order):
                wrong = order[(i+1) % 3]
                prefix = f"{p}-{i}-"
                for scenario, rows in cases(correct, wrong).items():
                    alias = prefix+str(len(tests))
                    ingest(alias, rows)
                    tests.append((scenario, alias, FACTS[correct]))
                bridge = prefix+"bridge"
                ingest(bridge, cases(correct, wrong)["independent"])
                for scenario, rows in [("two hops", cases(bridge, wrong)["independent"]),
                                       ("noisy two hops", cases(bridge, wrong)["copied noise"])]:
                    alias = prefix+str(len(tests))
                    ingest(alias, rows)
                    tests.append((scenario, alias, FACTS[correct]))
        graph = Memory(db.path).graph()
        # Reuse identical edge selection to isolate the effect of traversal.
        for alias in graph.samples:
            edge = graph.edge(alias)
            if edge["target"]:
                filtered[alias] = edge["target"]
        for case, alias, expected in tests:
            values = (FACTS.get(alias), lookup(FACTS, raw, alias, 1),
                      lookup(FACTS, raw, alias, 4), lookup(FACTS, filtered, alias, 1),
                      lookup(FACTS, filtered, alias, 4), graph.recall(alias)["value"])
            for method, result in zip(methods, values):
                label = "skip" if result is None else "hit" if result == expected else "wrong"
                totals[case, method][label] += 1
        print("Correct/wrong/abstained")
        print(f"{'case':22}", *(f"{m:>11}" for m in methods))
        for case in dict.fromkeys(t[0] for t in tests):
            def cell(m):
                return "/".join(str(totals[case,m][k]) for k in ("hit","wrong","skip"))
            print(f"{case:22}", *(f"{cell(m):>11}" for m in methods))
    return totals


def smoke():
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"memory.sqlite3"
        db = Memory(path)
        db.teach("red", "NOW")
        db.note("red", "fixture", "LOGS", "Check deployment logs.", "demo")
        for alias, target in [("ticket", "service"), ("service", "red")]:
            for s in ("a","b"):
                db.observe(alias, target, s, source=s, origin=alias+s)
        for s in ("a","b"):
            db.observe("echo", "red", s, source=s, origin="one")
        for model in ("smollm2", "llama32"):
            verify(model)
            with serve(model) as generate:
                agent = Agent(Memory(path), NAMES[model], generate)
                for label in ("ticket", "echo"):
                    row = agent.triage(dict(title="Delayed update", labels=[label]))
                    print(model, label, row["priority"], row["raw"], row["status"])
                    if label == "echo" and (row["status"] != "ask" or row["suggestion"] is not None):
                        raise RuntimeError("Unresolved suggestion escaped review")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--models", action="store_true", help="Also test two cached CPU models")
    if cli.parse_args().models:
        smoke()
    else:
        run()
