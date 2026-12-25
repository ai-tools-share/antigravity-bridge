"""Offline tests only. No CLI/model subprocess is permitted in this suite."""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from scripts import bridge as b

FULL = dict.fromkeys(b.SNAP_KEYS, 97.0)
MODELS = set().union(*b.ROUTES.values())
MSG = "synthetic-private-marker-928"


class Tests(unittest.TestCase):
    def setUp(self):
        # A test that forgets to mock the transport must fail, never call a provider.
        p = patch.object(b.subprocess, "run", side_effect=AssertionError("offline only"))
        self.addCleanup(p.stop)
        p.start()

    def route(self, quota=None, replies=None, models=None, kind="analysis", reserve=10):
        limits = FULL.copy() if quota is None else quota
        with patch.object(b, "catalog", return_value=MODELS if models is None else models), \
             patch.object(b, "quota", return_value=limits), \
             patch.object(b, "ask", side_effect=replies or [{"response": "ok"}]) as ask:
            r = b.auto_route(kind, MSG, reserve, 100)
            self.assertNotIn(MSG, json.dumps(r["record"]))
            return r, [x.args[0] for x in ask.call_args_list]

    def test_profiles_inputs_and_first_success_no_retry(self):
        for kind, pair in b.ROUTES.items():
            with self.subTest(kind=kind):
                r, calls = self.route(kind=kind)
                self.assertEqual(calls, [pair[0]])
                self.assertEqual(r["record"]["selected"], pair[0])
                self.assertEqual(r["record"]["quota_after"], FULL)
                self.assertNotEqual(pair[0].startswith("claude"), pair[1].startswith("claude"))

    def test_primary_skip_low_missing_or_unavailable(self):
        for q in ({**FULL, "gemini-5h": 0}, {**FULL, "gemini-weekly": 10},
                  {**FULL, "gemini-5h": None}, {**FULL, "gemini-5h": float("nan")},
                  {k:v for k,v in FULL.items() if k != "gemini-weekly"}):
            r,calls=self.route(quota=q)
            self.assertEqual(calls,[b.ROUTES["analysis"][1]])
            self.assertFalse(r["record"]["attempts"][0]["sent"])
        self.assertEqual(self.route(models={b.ROUTES["analysis"][1]})[1], [b.ROUTES["analysis"][1]])

    def test_both_unknown_exhausted_or_high_reserve(self):
        for limits, reserve in (({},10), (dict.fromkeys(b.SNAP_KEYS,0),0), (FULL,97)):
            r,calls=self.route(quota=limits,reserve=reserve)
            self.assertEqual(calls, [])
            self.assertEqual(r["record"]["status"],"handoff_needed")
            self.assertIsNone(r["response"])

    def test_retry_categories_limit_and_fallback(self):
        for status in ("timeout","model_unavailable","quota_or_rate_limit","service_unavailable"):
            r,calls=self.route(replies=[{"error_type":status},{"response":"fallback"}])
            self.assertEqual(calls,list(b.ROUTES["analysis"]))
            self.assertEqual(r["response"],"fallback")
            self.assertEqual(r["record"]["attempts"][0]["status"],status)
        r,calls=self.route(replies=[{"error_type":"timeout"}]*2)
        self.assertEqual(len(calls),2)
        self.assertEqual(r["record"]["status"],"handoff_needed")

    def test_unknown_auth_never_fan_out(self):
        for status in ("permission_or_policy","unclassified_error","no_final_result"):
            r,calls=self.route(replies=[{"error_type":status,"error":MSG}])
            self.assertEqual(len(calls),1)
            self.assertEqual(r["record"]["reason"],status)
        self.assertEqual(b.classify(ValueError("permission denied 429")), "permission_or_policy")

    def test_fresh_fallback_quota_and_postcheck_failure(self):
        with patch.object(b,"catalog",return_value=MODELS), patch.object(b,"quota",side_effect=[FULL,{},FULL]), \
             patch.object(b,"ask",return_value={"error_type":"timeout"}) as ask:
            self.assertEqual(b.auto_route("code",MSG,10,100)["record"]["reason"],"quota_unknown")
            self.assertEqual(ask.call_count,1)
        with patch.object(b,"catalog",return_value=MODELS), patch.object(b,"quota",side_effect=[FULL,ValueError(MSG)]), \
             patch.object(b,"ask",return_value={"response":"ok"}) as ask:
            r=b.auto_route("simple",MSG,10,60)
            self.assertIsNone(r["record"]["quota_after"])
            self.assertEqual(r["response"],"ok")
            self.assertEqual(ask.call_count,1)

    def test_one_deadline_including_metadata(self):
        clock=[0.]
        def consume(wait, val):
            def f(*args, timeout, **kwargs):
                used=min(wait,timeout)
                clock[0]+=used
                return val
            return f
        with patch.object(b.time,"monotonic",side_effect=lambda:clock[0]), \
             patch.object(b,"catalog",side_effect=consume(1,MODELS)), \
             patch.object(b,"quota",side_effect=consume(1,FULL)), \
             patch.object(b,"ask",side_effect=consume(60,{"error_type":"no_final_result"})):
            r=b.auto_route("analysis",MSG,10,30)
            self.assertLessEqual(clock[0],30.000001)
            self.assertEqual(len(r["record"]["attempts"]),2)
            self.assertTrue(all(x["sent"] for x in r["record"]["attempts"]))
            self.assertEqual(r["record"]["reason"],"no_final_result_at_deadline")

    def test_wire_restrictions(self):
        out=json.dumps({"event":"result","result":{"status":"SUCCESS","response":"42"}})
        with patch.object(b,"run",return_value=out) as run:
            self.assertEqual(b.ask(b.ROUTES["analysis"][0],"17+25",timeout=14)["response"],"42")
            args=run.call_args.args
            self.assertIn("--sandbox",args)
            self.assertIn("--no-server",args)
            self.assertIn("plan",args)
            self.assertIn("--disable-slash-commands",args)
            denied = json.loads(args[args.index("--settings")+1])["permissions"]["deny"]
            self.assertEqual(set(denied), {a+"(*)" for a in
                             ("read_file","write_file","command","mcp","read_url","execute_url","download_url")})
            self.assertEqual(run.call_args.kwargs["timeout"],14)
            self.assertFalse(run.call_args.kwargs.get("cli")=="codex")

    def test_transport_timeout_and_sanitized_env(self):
        import types
        with patch.object(b.tempfile,"TemporaryDirectory",
                          return_value=contextlib.nullcontext("/synthetic-sandbox")), \
             patch.dict(os.environ,{"OPENAI_API_KEY":"test-only","ANTHROPIC_AUTH_TOKEN":"test-only"}), \
             patch.object(b.subprocess,"run",return_value=types.SimpleNamespace(
                 returncode=0,stdout="{}",stderr="")) as proc:
            self.assertEqual(b.run("--flag",prompt=MSG,timeout=9), "{}")
            kw=proc.call_args.kwargs
            self.assertEqual(kw["cwd"],"/synthetic-sandbox")
            self.assertNotIn("OPENAI_API_KEY",kw["env"])
            self.assertNotIn("ANTHROPIC_AUTH_TOKEN",kw["env"])
            self.assertEqual(kw["env"]["MODEL_BRIDGE_CHILD"],"1")
            self.assertEqual(kw["timeout"],9)
            self.assertNotIn(MSG,str(proc.call_args.args))
            self.assertEqual(kw["input"],MSG)
        for exc,expect in ((subprocess.TimeoutExpired("agy",5),"timeout"),
                           (ValueError("resource_exhausted 429"),"quota_or_rate_limit"),
                           (ValueError("model not found"),"model_unavailable"),
                           (ValueError("service unavailable"),"service_unavailable")):
            with patch.object(b,"run",side_effect=exc):
                self.assertEqual(b.ask(b.ROUTES["code"][0],MSG,timeout=5)["error_type"],expect)

    def cli(self, args, body=MSG):
        out,err=io.StringIO(),io.StringIO()
        with patch.object(sys,"argv",["bridge.py",*args]),patch.object(sys,"stdin",io.StringIO(body)), \
             contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            rc=b.main()
        return rc,out.getvalue(),err.getvalue()

    def test_cli_manual_and_auto_contracts(self):
        with patch.object(b,"catalog",return_value={m:m for m in b.ALLOW}),patch.object(b,"quota",return_value=FULL), \
             patch.object(b,"ask",side_effect=lambda m,p,**kw:{"requested":m,"response":MSG}):
            for args in (["models"],["usage"],["ask","neon"],["ask","codex"],["review"],["review","codex","agy"]):
                with self.subTest(args=args):
                    rc,out,err=self.cli(args)
                    self.assertIn(rc,(None,0))
                    if args[0] in ("ask","review"):
                        self.assertEqual(len(json.loads(out)),1 if args[0]=="ask" else 2)
            rc,out,err=self.cli(["auto","code","--reserve","12","--deadline","90"])
            self.assertEqual(rc,0)
            self.assertEqual(json.loads(out)["record"],json.loads(err))
            self.assertNotIn(MSG,err)

    def test_preflight_failure_invalid_cli_and_recursion(self):
        with patch.object(b,"catalog",side_effect=ValueError(MSG)),patch.object(b,"ask") as a:
            rc,out,err=self.cli(["auto","analysis"])
            self.assertEqual(rc,2)
            self.assertEqual(json.loads(out)["record"]["status"],"handoff_needed")
            self.assertNotIn(MSG,err)
            a.assert_not_called()
        for args,body in ((["auto","unrecognized"],MSG),(["ask","not-a-model"],MSG),
                          (["auto","code","--reserve","nan"],MSG),(["auto","analysis"],"x"*60001)):
            with self.assertRaises(SystemExit):
                self.cli(args,body)
        with patch.dict(os.environ,MODEL_BRIDGE_CHILD="1"),self.assertRaises(SystemExit):
            self.cli(["auto","code"])


if __name__ == "__main__":
    unittest.main()
