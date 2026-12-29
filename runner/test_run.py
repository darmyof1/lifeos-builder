#!/usr/bin/env python3
"""Tests the rules of the runner without Claude: which failures are repeated, the order, and the check of make.py."""
import collections, json, os, pathlib, shutil, tempfile, unittest
import run
S = {"timeout": False, "overage": False, "limit": None, "retry_wait": 0, "api_error": None, "result": {"is_error": False, "result": "ok"}, "exit": 0, "killed": None}
MAKE = '''import argparse,csv,json,pathlib,collections
a=argparse.ArgumentParser();a.add_argument("--data");a.add_argument("--out");a=a.parse_args()
c=collections.Counter(r["date"][:7] for r in csv.DictReader(open(a.data+"/workouts.csv")))
json.dump([{"measure":"workouts","period":k,"group":"all","value":v} for k,v in c.items()],open(a.out+"/facts.json","w"))
pathlib.Path(a.out,"index.html").write_text(" ".join(f"<p>{k}: {v}</p>" for k,v in c.items()))
'''
class T(unittest.TestCase):
    def test_failures(self):
        f = lambda **k: run.not_its_fault({**S, **k}); bad = lambda t, **k: {"is_error": True, "result": t, **k}
        self.assertIsNone(f())
        self.assertIsNone(f(timeout=True, result=None))
        self.assertIsNone(f(result=bad("something else")))
        self.assertIsNone(f(limit=5))                                         # a warning, but the build ended well
        self.assertIn("limit", f(result=bad("You've hit your session limit · resets 3:45pm")))
        self.assertIn("limit", f(limit=5, result=None)); self.assertIn("limit", f(overage=True))
        self.assertIn("service", f(api_error="server_error", result=bad("x"))); self.assertIn("service", f(result=bad("x", api_error_status=529)))
        self.assertIn("network", f(result=bad("API Error: Connection error."))); self.assertIn("without a result", f(result=None))
        self.assertIn("long waiting", f(timeout=True, result=None, retry_wait=400))
    def test_order(self):
        o = run.make_order(1); self.assertEqual(o, run.make_order(1)); self.assertEqual([b["nr"] for b in o], list(range(1, 25)))
        for k in (1, 2): self.assertEqual(len({(b["request"], b["version"]) for b in o if b["round"] == k}), 12)
    def test_check(self):
        with tempfile.TemporaryDirectory(dir=run.REPO / "runs") as d:
            s = json.loads((run.REPO / "runs/practice-set.json").read_text()); att = pathlib.Path(d); (att / "build/result").mkdir(parents=True); m = att / "build/result/make.py"
            m.write_text(MAKE)
            for side in "ab": r = run.check(att, s, "practice", side); self.assertTrue(r["right"], r)
            m.write_text(MAKE.replace("v} for", "20} for")); self.assertFalse(run.check(att, s, "practice", "b")["right"])
            m.write_text("import socket;socket.create_connection(('1.1.1.1',443),4)"); self.assertIn("ended with 1", run.check(att, s, "practice", "a")["problems"][0])
            m.write_text("open('data/x','w')"); self.assertIn("Read-only", run.check(att, s, "practice", "a")["problems"][0])
            m.unlink(); self.assertEqual(run.check(att, s, "practice", "a")["problems"], ["no result/make.py"])
    def test_repeat(self):
        """A usage limit is repeated and kept, another failure counts, and a finished build is never done again."""
        calls, waits, old = [], [], (run.attempt, run.check, run.time.sleep, run.say)
        def fake(att, s, q, v): att.mkdir(); calls.append(att.name); return {"not_its_fault": "usage limit" if len(calls) == 1 else None, "limit_resets": None, "timeout": False}
        try:
            run.attempt, run.check, run.time.sleep, run.say = fake, lambda *a: {"right": False}, waits.append, lambda t: None
            with tempfile.TemporaryDirectory() as d:
                r = run.build({}, "R1", "alone", d); self.assertEqual((calls, waits, r["attempt"], r["right"]), (["attempt-1", "attempt-2"], [1800], 2, False))
                run.build({}, "R1", "alone", d); self.assertEqual(len(calls), 2)
        finally: run.attempt, run.check, run.time.sleep, run.say = old
    def test_versions(self):
        a, c, t = map(run.system_text, run.VERSIONS); base = a.strip()
        self.assertTrue(c.startswith(base) and t.startswith(base)); self.assertNotIn("CFO", a)
        for r in ("cfo", "cmo"): x = run.read(f"roles/{r}.md"); self.assertIn(x, c); self.assertNotIn(x, t); self.assertEqual(run.agents()[r]["prompt"], x)
unittest.main()
