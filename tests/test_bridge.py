import io
import json
import unittest
from unittest.mock import patch

from scripts import bridge as b


class BridgeTests(unittest.TestCase):
    def test_catalog_filters_unapproved_models(self):
        raw = "gemini-4-neon-xhigh Neon\ngemini-helium-high Helium\ngemini-pro-orchestrator Auto"
        with patch.object(b, "run", return_value=raw):
            self.assertEqual(b.catalog(), {b.DEFAULT["neon"]: "Neon"})

    def test_no_direct_claude(self):
        with patch.object(b, "run") as run:
            self.assertIn("error", b.ask("claude", "hello"))
            run.assert_not_called()

    def test_opus_through_agy(self):
        result = {"event": "result", "result": {"status": "SUCCESS", "response": "OK"}}
        with patch.object(b, "run", return_value=json.dumps(result)) as run:
            self.assertEqual(b.ask(b.DEFAULT["opus"], "example")["response"], "OK")
            self.assertIn("--sandbox", run.call_args.args)
            self.assertNotIn("example", run.call_args.args)

    def test_empty_result(self):
        with patch.object(b, "run", return_value=""):
            self.assertIn("error", b.ask(b.DEFAULT["neon"], "hello"))

    def test_exhausted_quota_blocks_calls(self):
        with patch("sys.argv", ["bridge", "ask", "neon"]), \
             patch("sys.stdin", io.StringIO("test")), \
             patch.object(b, "catalog", return_value=b.ALLOW), \
             patch.object(b, "quota", return_value={"gemini-weekly": 100, "gemini-5h": 0}), \
             patch.object(b, "ask") as ask:
            with self.assertRaises(ValueError):
                b.main()
            ask.assert_not_called()

    def test_codex_requires_chatgpt(self):
        with patch.object(b, "run", return_value="API key") as run:
            self.assertIn("error", b.ask("codex", "hello"))
            self.assertEqual(run.call_count, 1)
