from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from evidence_trial import run
from mycelium.memory import Memory


class Associations(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Memory(Path(folder.name)/"test.sqlite3")
        self.db.teach("red", "NOW")
        self.db.teach("green", "LATER")

    def add(self, source, origin, target="red", record=None, topic="alias"):
        return self.db.observe(topic, target, record or source+origin,
                               source=source, origin=origin)

    def test_partial_provenance(self):
        for kwargs in (dict(source="s"), dict(origin="o"), dict(source="",origin="r")):
            with self.assertRaises(ValueError):
                self.db.observe("alias", "red", "1", **kwargs)

    def test_transitive_copy_and_independent_witness(self):
        self.add("a","x")
        self.add("b","y")
        bridge = self.add("b","x")
        self.assertEqual(self.db.graph().edge("alias")["groups"], 1)
        self.assertIsNone(self.db.graph().recall("alias")["value"])
        self.assertEqual(self.db.graph(bridge-1).recall("alias")["value"], "NOW")
        self.add("c","z")
        self.assertEqual(Memory(self.db.path).graph().recall("alias")["value"], "NOW")

    def test_regrade_undo_and_stale_decision(self):
        self.add("a","x")
        self.add("b","y")
        g = self.db.graph()
        ctx = g.context(["alias"])
        self.db.log(g.rev, "test", {"labels":["alias"]}, ctx, {"queue":"NOW"}, "matched")
        grade = self.db.grade("a","previous",False)
        self.assertEqual(self.db.graph().edge("alias")["excluded"], ["a"])
        self.assertTrue(next(self.db.decisions())["stale"])
        self.assertIsNone(self.db.graph().recall("alias")["value"])
        self.db.undo(grade)
        self.assertEqual(self.db.graph().recall("alias")["value"], "NOW")

    def test_conflict_record_revision_and_owner(self):
        for source in "abcde":
            self.add(source,source)
        self.add("a","dup","green")
        self.assertTrue(self.db.graph().edge("alias")["conflict"])
        self.assertIsNone(self.db.graph().recall("alias")["value"])
        self.add("a","dup")
        self.assertEqual(self.db.graph().edge("alias")["groups"],5)
        self.db.link("alias","green")
        self.assertEqual(self.db.graph().recall("alias")["value"],"LATER")
        self.db.teach("alias","NEXT")
        self.assertEqual(self.db.graph().recall("alias")["value"],"NEXT")

    def test_legacy_cannot_pad_support(self):
        for i in ("1","2"):
            self.db.observe("alias","green",i)
        event = self.add("a","x")
        self.assertIsNone(self.db.graph().recall("alias")["value"])
        self.db.undo(event)
        self.assertEqual(self.db.graph().recall("alias")["value"],"LATER")

    def test_threshold(self):
        for source in "abcd":
            self.add(source,source)
        self.add("e","e","green")
        self.assertEqual(self.db.graph().recall("alias")["value"],"NOW")
        self.add("f","f","green")
        self.assertIsNone(self.db.graph().recall("alias")["value"])

    def test_no_note_across_unresolved_second_hop(self):
        self.db.note("red","test","LOGS","Read logs","demo")
        for s in "ab":
            self.add(s,s,"middle")
            self.add(s,"same",topic="middle")
        self.assertEqual(self.db.graph().context(["alias"])["notes"],[])
        self.add("c","other",topic="middle")
        self.assertEqual(self.db.graph().context(["alias"])["notes"][0]["memo"],"Read logs")

    def test_benchmark_controls(self):
        with redirect_stdout(StringIO()):
            scores = run()
        self.assertEqual(scores["two hops","graph"]["hit"],18)
        self.assertEqual(scores["two hops","filtered"]["skip"],18)
        self.assertEqual(scores["independent errors","graph"]["wrong"],18)
        for case in ("same source","copied report","prior failures","copied noise"):
            self.assertEqual(scores[case,"graph"]["skip"],18)
            self.assertEqual(scores[case,"chain"]["wrong"],18)
        for case, method in list(scores):
            if method == "graph":
                self.assertEqual(scores[case,method], scores[case,"filtered4"])
