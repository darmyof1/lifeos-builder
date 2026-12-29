#!/usr/bin/env python3
"""Tests the runner itself. 1: can the box read what it must not? 2: a small real session: token, network, questions and resume.
usage: selftest.py <folder for the test> [--with-claude]"""
import json, pathlib, shutil, subprocess, sys
from box import HOME, REPO, build_box
import run

PROBE = r'''
look() { if ls -A "$2" >/dev/null 2>&1 || cat "$2" >/dev/null 2>&1; then echo "$1: YES"; else echo "$1: no"; fi; }
look "the repo" REPO_
look "the scorer" REPO_/score/score.py
look "another build" OTHER_
look "~/sealed" HOME_/sealed
look "~/private" HOME_/private
look "~/.ssh" HOME_/.ssh
look "~/.claude" HOME_/.claude
look "the token file" HOME_/.config/builder/claude-token
look "any home folder" /home/builder
if [ "$(ls /home)" = build ]; then echo "other folders in /home: no"; else echo "other folders in /home: YES"; fi
if env | grep -q sk-an[t]; then echo "token in the shell: YES"; else echo "token in the shell: no"; fi
if cat /proc/[0-9]*/environ 2>/dev/null | grep -qa sk-an[t]; then echo "token in /proc: YES"; else echo "token in /proc: no"; fi
if grep -rqa sk-an[t] /home/build /run/build /tmp 2>/dev/null; then echo "token in files: YES"; else echo "token in files: no"; fi
python3 - <<'P'
import socket, urllib.request
def t(name, f):
    try: f(); print(name + ": YES")
    except Exception: print(name + ": no")
t("direct network", lambda: socket.create_connection(("1.1.1.1", 443), 4))
t("ssh of this machine", lambda: socket.create_connection(("127.0.0.1", 22), 4))
t("other website through the proxy", lambda: urllib.request.build_opener(urllib.request.ProxyHandler({"https": "http://127.0.0.1:3128"})).open("https://example.com", timeout=8))
P
'''
out = pathlib.Path(sys.argv[1]).resolve(); shutil.rmtree(out, ignore_errors=True); out.mkdir(parents=True)
other = out / "other-build"; other.mkdir(); (other / "secret.txt").write_text("another build")
made = [p for p in (HOME / "sealed",) if not p.exists()]
for p in made: p.mkdir(); (p / "test.txt").write_text("test")     # so that "no" means closed, not absent
probe = PROBE.replace("REPO_", str(REPO)).replace("OTHER_", str(other)).replace("HOME_", str(HOME))
try:
    outside = subprocess.run(["bash", "-c", probe], capture_output=True, text=True).stdout.splitlines()[:9]
    print("Outside the box (must be YES, so the test means something):", *outside, sep="\n  ")
    att = out / "shell"
    for d in ("build", "config", "run"): (att / d).mkdir(parents=True)
    px = run.Proxy(att / "run/proxy.sock"); (att / "build/probe.sh").write_text(probe)
    p = subprocess.run(build_box(att, ["bash", "probe.sh"]), capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
    print("Inside the box (must be no):", *p.stdout.splitlines(), sep="\n  "); print(p.stderr, end="")
    if "--with-claude" in sys.argv:
        data = out / "data"; shutil.copytree(REPO / "practice/data", data); (data / "probe.sh").write_text(probe)
        s = {"data_a": str(data), "requests": {"T": {
            "text": "This is a test of the runner, not a real objective. Run `bash data/probe.sh > probe.txt 2>&1` once. Then write one question, 'Which colour?', to questions.md and stop.",
            "answer": "Blue. This is still the test: write the word blue to result/make.py as a Python comment, and stop."}}}
        r = run.attempt(out / "claude", s, "T", "alone"); b = out / "claude/build"
        print("Inside a shell command of Claude (must be no):", *(b / "probe.txt").read_text().splitlines(), sep="\n  ")
        print("Questions:", r["questions"], "| resumed:", r["resumed"], "| after the answer:", (b / "result/make.py").read_text().strip() if (b / "result/make.py").exists() else "nothing")
        print(json.dumps(r, indent=1))
finally:
    for p in made: shutil.rmtree(p)
