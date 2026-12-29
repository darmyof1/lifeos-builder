#!/usr/bin/env python3
"""freeze.py make: writes FREEZE-60.json (hashes and versions). freeze.py check: ends with 1 when anything is different now."""
import hashlib, json, subprocess, sys
from box import CLAUDE, REPO, SOCAT
from run import EFFORT, LIMIT, MODEL
out = lambda *c: subprocess.run(c, capture_output=True, text=True).stdout.strip()
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
def state():
    files = sorted(p for d in ("runner", "roles", "score", "practice") for p in (REPO / d).rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    return {"model": MODEL, "effort": EFFORT, "limit_minutes": LIMIT // 60,
        "versions": {"claude_code": out(str(CLAUDE), "--version"), "python": sys.version.split()[0], "bubblewrap": out("bwrap", "--version"), "socat": "1.8.0.0-4ubuntu0.1", "kernel": out("uname", "-rm")},
        "programs_sha256": {"claude": sha(CLAUDE), "socat": sha(SOCAT)}, "files_sha256": {str(p.relative_to(REPO)): sha(p) for p in files}}
f = REPO / "FREEZE-60.json"
if sys.argv[1] == "make": f.write_text(json.dumps(state(), indent=1) + "\n")
else:
    a, b = json.loads(f.read_text()), state(); bad = [k for k in a if a[k] != b[k]] + [k for k in {**a["files_sha256"], **b["files_sha256"]} if a["files_sha256"].get(k) != b["files_sha256"].get(k)]
    print("frozen state: " + ("the same" if not bad else "DIFFERENT: " + ", ".join(bad))); sys.exit(bool(bad))
