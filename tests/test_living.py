from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mycelium import living
from mycelium.web import Handler


class LivingDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = living.build()

    def test_all_twelve_paths_and_undo(self):
        cases = self.data["cases"]
        self.assertEqual(self.data["mode"], "scripted")
        self.assertEqual(set(cases), set(living.QUEUES))
        for priority, case in cases.items():
            self.assertEqual(case["saved"]["priority"], priority)
            self.assertEqual(case["saved"]["stale"], [])
            self.assertEqual(set(case["readers"]), set(living.READERS))
            for reader in case["readers"].values():
                self.assertEqual(reader["path"], ["support/renewal", "payment/retry", living.TOPIC])
                self.assertEqual(reader["shared"]["queue"], priority)
                self.assertEqual(reader["shared"]["check"], case["note"]["check"])
                self.assertEqual(reader["cold"], dict(queue="LATER", check="OWNER"))
                self.assertEqual(set(reader["changes"]), set(cases)-{priority})
                for value, branch in reader["changes"].items():
                    self.assertEqual(branch["changed"]["priority"], value)
                    self.assertEqual(branch["restored"]["priority"], priority)
                    self.assertEqual(branch["changed"]["stale"], ["215"])
                    self.assertEqual(branch["restored"]["stale"], ["215"])
                    self.assertLess(case["saved"]["rev"], branch["changed"]["rev"])
                    self.assertLess(branch["changed"]["rev"], branch["restored"]["rev"])

    def test_standalone_is_current_and_escapes_notes(self):
        self.assertEqual(living.TEMPLATE.read_text(encoding="utf-8"), living.render(self.data))
        hostile = dict(memo="</script><script>window.unwanted=true</script>")
        page = living.render(hostile)
        embedded = page.split('<script id="trace" type="application/json">')[1].split('</script>')[0]
        self.assertNotIn("<", embedded)
        self.assertEqual(json.loads(embedded), hostile)

    def test_no_model_fallback_on_failure(self):
        with patch.object(living, "verify", side_effect=FileNotFoundError), \
             patch.object(living, "scripted") as stub:
            with self.assertRaises(FileNotFoundError):
                living.build(models=True)
            stub.assert_not_called()

    def test_process_order_with_stubbed_runtime(self):
        events = []

        @contextmanager
        def fake_server(model):
            events.append(("start", model))
            with living.scripted(model) as answer:
                yield answer
            events.append(("end", model))

        with patch.object(living, "serve", fake_server), patch.object(living, "verify"):
            recorded = living.build(models=True)
        self.assertEqual(recorded["mode"], "recorded")
        self.assertEqual(events, [(event, model) for model in ("qwen25", *living.READERS)
                                  for event in ("start", "end")])

    def test_static_route_only_and_host_check(self):
        handler = object.__new__(Handler)
        with patch.object(handler, "valid_host", return_value=True) as host, \
             patch.object(handler, "send") as send:
            handler.path = "/demo"
            handler.do_GET()
            send.assert_called_with(200, living.TEMPLATE.read_bytes(), "text/html")
            handler.path = "/demo/../memory.py"
            handler.do_GET()
            send.assert_called_with(404, {})
            host.return_value = False
            handler.path = "/demo"
            handler.do_GET()
            send.assert_called_with(404, {})

    def test_existing_file_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp)/"demo.html"
            file.write_text("existing")
            with patch("sys.argv", ["living", "--output", str(file)]), patch("sys.stderr"):
                with self.assertRaises(SystemExit):
                    living.main()
            self.assertEqual(file.read_text(), "existing")
