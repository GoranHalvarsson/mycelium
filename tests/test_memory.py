from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from mycelium import Memory
from mycelium.agent import Agent, card, parse
from mycelium.web import action


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"test.sqlite3"
        self.m=Memory(self.path)
        self.issue=dict(title="A test card",labels=["bug"],number=1)

    def fake(self,answer,model="test"):
        def infer(request):
            self.prompt=request["messages"][-1]["content"]
            return dict(model=model,content=json.dumps(answer),stop="stop")
        return Agent(self.m,model,infer)

    def test_owner_is_authoritative(self):
        self.m.teach("bug","NOW")
        for a in range(10):
            self.m.report("bug","LATER","s"+str(a),str(a))
        self.assertEqual(Memory(self.path).graph().recall("bug")["value"],"NOW")

    def test_generic_relation(self):
        self.m.teach("accounts","billing","team")
        self.m.link("invoice","accounts")
        self.assertEqual(self.m.graph().recall("invoice","team")["value"],"billing")
        self.assertIsNone(self.m.graph().recall("invoice")["value"])

    def test_duplicated_import_does_not_count_twice(self):
        self.m.teach("bug","NOW")
        self.m.observe("defect","bug","ticket1")
        self.m.observe("defect","bug","ticket1")
        self.assertEqual(self.m.graph().recall("defect")["status"],"ambiguous")
        self.m.observe("defect","bug","ticket2")
        self.assertEqual(self.m.graph().recall("defect")["value"],"NOW")
        self.m.observe("defect","inbox","ticket3")
        self.assertIsNone(self.m.graph().recall("defect")["value"])

    def test_one_upstream_many_reports(self):
        for i in range(7):
            self.m.report("incident","LATER",str(i),"same-record")
        self.assertIsNone(self.m.graph().recall("incident")["value"])
        self.m.report("incident","LATER","extra","new-record")
        self.assertEqual(self.m.graph().recall("incident")["value"],"LATER")

    def test_grading_source_controls_eligibility(self):
        self.m.report("test","NOW","left","a")
        self.m.report("test","NOW","right","b")
        self.m.grade("left","one",False)
        self.assertIsNone(self.m.graph().recall("test")["value"])
        for i in range(5):self.m.grade("left","one",True)
        self.assertEqual(self.m.graph().trust("left"),.6)
        self.assertEqual(self.m.graph().recall("test")["value"],"NOW")

    def test_cycle_and_depth(self):
        self.m.link("a","b");self.m.link("b","a")
        self.assertEqual(self.m.graph().recall("a")["status"],"cycle")
        for i in range(7):self.m.link(str(i),str(i+1))
        self.assertEqual(self.m.graph().recall("0")["status"],"depth_limit")

    def test_owner_override_and_reversal(self):
        first=self.m.teach("bug","LATER")
        second=self.m.teach("bug","NOW")
        with self.assertRaises(ValueError):self.m.undo(first)
        self.assertEqual(self.m.graph(first).recall("bug")["value"],"LATER")
        self.assertEqual(self.m.graph(second).recall("bug")["value"],"NOW")
        third=self.m.undo(second)
        self.assertEqual(self.m.graph().recall("bug")["value"],"LATER")
        self.m.undo(third)
        self.assertEqual(self.m.graph().recall("bug")["value"],"NOW")

    def test_return_stage_reverses_only_its_own_correction(self):
        from validate import perform

        def infer(request):
            return dict(model=request["model"],stop="stop",
                        content=json.dumps(dict(queue="NOW",check="LOGS")))

        for initial in ("LATER","NOW","NEXT"):
            with self.subTest(initial=initial):
                db=Memory(self.path.with_name(initial+".sqlite3"))
                db.teach("kind/bug",initial)
                db.link("support/defect","kind/bug")
                previous=db.graph().rev
                result=perform("return",db,infer)
                self.assertEqual(result["before"]["priority"],initial)
                self.assertGreater(result["change"],previous)
                self.assertNotEqual(result["after"]["priority"],initial)
                self.assertEqual(result["restored"]["priority"],initial)
                self.assertEqual(db.graph().recall("kind/bug")["value"],initial)
                self.assertEqual(db.history()[-1]["restores"],result["change"])

    def test_graph_paths_revalidate(self):
        self.m.link("payment","support")
        self.m.link("support","bug")
        self.m.teach("bug","NEXT")
        self.m.teach("docs","NEXT")
        a=self.fake(dict(queue="NEXT",check="LOGS"))
        a.triage(dict(self.issue,labels=["payment"]))
        a.triage(dict(self.issue,labels=["docs"]))
        self.m.teach("bug","NOW")
        first,other=list(self.m.decisions())
        self.assertTrue(first["stale"]);self.assertFalse(other["stale"])
        self.assertEqual(first["current"]["priority"],"NOW")
        self.assertEqual(len(first["context"]["proofs"][0]["path"]),3)

    def test_duplicate_write_race(self):
        with ThreadPoolExecutor(4) as e:
            ids=list(e.map(lambda _:self.m.teach("a","NOW"),range(10)))
        self.assertEqual(len(set(ids)),1)

    def test_event_ledger_read_only(self):
        self.m.teach("bug","NEXT")
        with closing(self.m.connect()) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE events SET topic='different'")

    def test_no_self_training(self):
        reply=self.fake(dict(queue="NOW",check="LOGS")).triage(self.issue)
        self.assertEqual(reply["status"],"ask")
        self.assertIsNone(reply["suggestion"])
        self.assertFalse(self.m.history())

    def test_model_disagreement(self):
        self.m.teach("bug","NOW")
        result=self.fake(dict(queue="LATER",check="SPEC")).triage(self.issue)
        self.assertEqual((result["status"],result["suggestion"]),("review",None))
        self.assertEqual(result["priority"],"NOW")

    def test_conflicting_labels(self):
        self.m.teach("bug","NOW");self.m.teach("parked","LATER")
        result=self.fake(dict(queue="LATER",check="LOGS")).triage(dict(self.issue,labels=["bug","parked"]))
        self.assertEqual(result["status"],"ask")
        self.assertEqual(result["context"]["status"],"conflict")

    def test_isolated_cold_call(self):
        self.m.teach("bug","NOW")
        self.m.note("bug","author","DUPLICATE","private test","one")
        self.fake(dict(queue="NOW",check="DUPLICATE")).triage(self.issue,cold=True)
        self.assertNotIn("private test",self.prompt)
        self.assertIsNone(json.loads(self.prompt)["saved"]["priority"])
        self.assertFalse(list(self.m.decisions()))

    def test_handoff_received_by_new_agent(self):
        self.m.teach("bug","NOW")
        self.fake(dict(check="LOGS",memo="Inspect boot logs"),"a").handoff(self.issue)
        self.m=Memory(self.path)
        r=self.fake(dict(queue="NOW",check="LOGS"),"b").triage(dict(self.issue,title="New issue"))
        self.assertEqual(r["status"],"matched")
        self.assertIn("Inspect boot logs",self.prompt)
        self.assertNotIn("A test card",self.prompt)
        self.assertEqual(r["context"]["notes"][0]["author"],"a")

    def test_unsafe_response_stops(self):
        for output in ['{"queue":"NOW","queue":"LATER","check":"LOGS"}',
                       '{"queue":"NOW","check":"LOGS","command":"export"}','{}','[]']:
            with self.assertRaises(ValueError):
                parse(dict(model="model",stop="stop",content=output),"read","model")
        self.assertFalse(self.m.history())

    def test_reject_invalid_preference(self):
        with self.assertRaises(ValueError):self.m.teach("a","SOON")
        with self.assertRaises(ValueError):card(dict(title=" ",labels=["x"]))
        with self.assertRaises(ValueError):card(dict(title="hi",labels="abc"))

    def test_web_cannot_dispatch_unknown_action(self):
        with self.assertRaises(ValueError):action(self.m,dict(action="push"))
        self.assertFalse(self.m.history())


if __name__=="__main__":
    unittest.main()
