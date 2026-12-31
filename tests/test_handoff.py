from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, call

import sprite_guard as guard
from mycelium import github, handoff
from mycelium.memory import compact


class BillingTests(unittest.TestCase):
    def setUp(self):
        self.bill = dict(organization="owner", plan="Free", billed_by_parent=False,
                         card_on_file=True, period=dict(usage_cents=5), unavailable=[],
                         credits=[dict(name="Free Plan Credit", remaining_cents=495)])
        self.sprite = dict(name="test", organization="owner", url_settings=dict(auth="sprite"),
                           spend_limit=dict(amount_cents=100, month_spend_cents=4, reached=False))

    def test_live_plan_label_and_actual_remaining_credit(self):
        bill = dict(self.bill, plan="Free Plan")
        self.assertEqual(guard.check_billing(bill, "owner"), 5)
        for credits in ([], None, [dict(name="Other", remaining_cents=500)],
                        [dict(name="Free Plan Credit", remaining_cents=99)]):
            with self.assertRaises(ValueError):
                guard.check_billing(dict(bill, credits=credits), "owner")

    def test_denied_operations_never_touch_a_sprite(self):
        for op, args in [("push", ["a","b"]), ("pull", ["a","b"]), ("exec", ["uname"]),
                         ("stream", ["bash", "assets.sh"])]:
            for bill in [dict(self.bill, plan=p) for p in (None, "Developer", "Team", "Free Plan Trial")] + [
                    dict(self.bill, organization="other"), dict(self.bill, billed_by_parent=True),
                    dict(self.bill, card_on_file=False), dict(self.bill, period=None),
                    dict(self.bill, period=dict(usage_cents=401)), dict(self.bill, unavailable=["usage"])]:
                with patch.object(guard, "control", return_value=bill) as observe, \
                     patch.object(guard.subprocess, "call") as workload:
                    with self.assertRaises(ValueError):
                        guard.guarded("owner", "test", op, args)
                    observe.assert_called_once_with("billing", "-o", "owner")
                    workload.assert_not_called()

    def test_missing_limits_wrong_owner_and_public_access_fail_closed(self):
        for key, value in [("amount_cents", 0), ("amount_cents", 101), ("amount_cents", "100"),
                           ("reached", True), ("reached", None), ("month_spend_cents", 100),
                           ("month_spend_cents", True), ("month_spend_cents", None)]:
            info = dict(self.sprite, spend_limit={**self.sprite["spend_limit"], key:value})
            with self.assertRaises(ValueError):
                guard.check_limit(info, "owner", "test")
        for change in (dict(spend_limit=None), dict(url_settings={"auth":"public"}),
                       dict(organization="elsewhere"), dict(name="other")):
            with self.assertRaises(ValueError):
                guard.check_limit({**self.sprite, **change}, "owner", "test")

    def test_large_downloads_are_bounded_and_do_not_forward_ports(self):
        with patch.object(guard, "control", side_effect=[self.bill, self.sprite]), \
             patch.object(guard.subprocess, "call", return_value=0) as workload, \
             patch("sys.stderr"):
            guard.guarded("owner", "test", "stream", ["bash", "assets.sh"])
            workload.assert_called_once_with([
                "fly", "sprites", "exec", "--no-stdin", "--no-port-forward", "--timeout", "12m",
                "-o", "owner", "-s", "test", "--", "bash", "assets.sh"])

    def test_check_each_time_and_do_not_allow_target_override(self):
        with patch.object(guard, "control", side_effect=[self.bill, self.sprite]*3) as observe, \
             patch.object(guard.subprocess, "call", return_value=0) as workload, \
             patch("sys.stderr"):
            guard.guarded("owner", "test", "exec", ["python3", "-V"])
            guard.guarded("owner", "test", "pull", ["in", "out"])
            with self.assertRaises(ValueError):
                guard.guarded("owner", "test", "pull", ["other:in", "out"])
            self.assertEqual(observe.call_args_list, [
                call("billing", "-o", "owner"), call("sprites","info","-o","owner","-s","test")]*3)
            self.assertEqual(workload.call_count, 2)
            self.assertEqual(workload.call_args_list[0].args[0],
                ["fly","sprites","exec","--http-post","-o","owner","-s","test","--","python3","-V"])


class GatewayTests(unittest.TestCase):
    def test_only_connected_internal_github(self):
        base = "http://sprite.internal/v1/gateway/github"
        with patch.object(github.subprocess, "run") as process:
            for match, url in [("available", base), ("restricted", base),
                               ("connected", "https://api.github.com"), ("connected", base+"/../other")]:
                process.return_value.stdout = compact(dict(match=match, connector=dict(gateway_base_url=url)))
                with self.assertRaises(RuntimeError):
                    github.gateway()
            process.return_value.stdout = compact(dict(match="connected",
                                                       connector=dict(gateway_base_url=base+"/work/")))
            self.assertEqual(github.gateway(), base+"/work")

    def test_only_two_open_distinct_issues(self):
        a = dict(state="open", title="A", labels=[dict(name="kind/bug"),dict(name="unrelated")],
                 number=1, body="never persist", user={"login":"not needed"})
        b = dict(a, number=2, title="B")
        inputs = [dict(b, pull_request={}),dict(b, state="closed"),dict(b, labels=[]),a,
                  dict(a, number=2),dict(a, title="duplicate id")]
        with self.assertRaises(ValueError):
            github.pair(inputs, "kind/bug", set())
        pair = github.pair(inputs+[b], "kind/bug", set())
        self.assertEqual(pair["example"],dict(title="B", number="2",labels=["kind/bug"]))
        self.assertEqual(pair["issue"]["number"],"1")
        self.assertNotIn("never persist", compact(pair))

    def test_live_request_is_a_read_without_authorization_or_fallback(self):
        with patch.object(github.request, "build_opener") as build:
            res = build.return_value.open.return_value.__enter__.return_value
            res.status = 200
            res.read.return_value = b"[]"
            base = "http://sprite.internal/v1/gateway/github"
            github.read_page(base, "kind/bug")
            req = build.return_value.open.call_args.args[0]
            self.assertEqual(req.get_method(), "GET")
            self.assertNotIn("Authorization",req.headers)
            self.assertTrue(req.full_url.startswith(base+"/repos/kubernetes/kubernetes/issues?"))
            self.assertIn("labels=kind%2Fbug",req.full_url)
            with patch.object(github,"gateway",return_value=base), self.assertRaises(ValueError):
                github.snapshot(True, None)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)/"trial"
        hashes = {p[1][:-5]:p[2] for line in (handoff.ROOT/"assets.sh").read_text().splitlines()
                  if (p:=line.split()) and len(p)==4 and p[0]=="fetch_asset" and p[1].endswith(".gguf")}
        for p in (patch.object(handoff,"serve",self.stub),patch.object(handoff,"verify",hashes.get)):
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    @contextmanager
    def stub(model):
        def generate(req):
            obj = json.loads(req["messages"][-1]["content"])
            if "example" in obj:
                out = dict(check="LOGS",memo="Inspect logs </script> before deciding.")
            else:
                out = dict(check="LOGS",queue=obj["saved"]["priority"] or "NEXT")
            return dict(model=req["model"],content=compact(out),stop="stop",usage=dict(completion_tokens=10))
        yield generate

    def test_replay_and_isolation(self):
        for stage in handoff.STAGES:
            handoff.run(stage,self.folder)
        data = handoff.replay(self.folder)
        self.assertEqual(data["source"]["source"],"archive")
        self.assertNotIn("logs </script>",handoff.dashboard(data))
        self.assertEqual(data["stages"]["read"]["output"]["correction"]["affected"],[1])
        for stage in ("read","swap"):
            calls = handoff.load(self.folder/(stage+".json"))["calls"]
            prompts = [json.loads(c["prompt"]["messages"][-1]["content"]) for c in calls]
            self.assertEqual(sum(bool(p["saved"]["memos"]) for p in prompts),3)
            self.assertTrue(all(not p["saved"]["memos"] for p in prompts if not p["saved"]["priority"]))
        p=self.folder/"read.json"
        packet=handoff.load(p)
        packet["calls"][0]["prompt"]["seed"]=1
        p.write_text(compact(packet))
        with self.assertRaisesRegex(ValueError,"Prompt mismatch"):
            handoff.replay(self.folder)

    def test_reject_modified_memory_or_reused_folder(self):
        handoff.run("seed",self.folder)
        with self.assertRaises(FileExistsError):
            handoff.run("seed",self.folder)
        handoff.Memory(self.folder/"memory.sqlite3").teach("extra","NEXT")
        with self.assertRaisesRegex(ValueError,"Ledger changed"):
            handoff.run("read",self.folder)
