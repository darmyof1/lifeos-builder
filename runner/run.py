#!/usr/bin/env python3
"""The runner of the Builder pilot.
  run.py one --set SET --request R --version alone|checklist|team --out FOLDER    one build
  run.py all --set SET --order runner/order.json --out FOLDER                     all builds of the order, one at a time; go on after a stop
  run.py order --seed N                                                           print the order of the 24 builds
SET is a JSON file: data_a, data_b, truth_a, truth_b (paths) and requests: {name: {"text": ..., "answer": ...}}"""
import argparse, datetime, fcntl, json, os, pathlib, random, re, shutil, signal, subprocess, sys, threading, time, uuid
from box import CLAUDE, HOME, REPO, Proxy, build_box, test_box

MODEL, EFFORT, LIMIT = "claude-opus-5-6", "medium", 30 * 60
VERSIONS = ("alone", "checklist", "team")
TOOLS = ["Bash", "Read", "Write", "Edit", "Glob", "Grep"]
TOKEN = HOME / ".config/builder/claude-token"
RETRY_WAIT = 180      # seconds of waiting for the API after which a timeout is not the fault of the build
MAX_ATTEMPTS = 8
now = lambda: datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
read = lambda *p: REPO.joinpath(*p).read_text(encoding="utf-8").strip()

def system_text(version):
    t = [read("roles/cio.md"), read("roles/house-rules.md")]
    if version == "team": t.append(read("runner/prompts/team.md"))
    if version == "checklist": t += [read("runner/prompts/checklist.md"), "### The CFO\n" + read("roles/cfo.md"), "### The CMO\n" + read("roles/cmo.md")]
    return "\n\n".join(t) + "\n"

def agents():
    d = {"cfo": "The CFO: looks at money and exact numbers. Reads and advises, does not build.",
         "cmo": "The CMO, chief of metrics: looks at measures and clarity. Reads and advises, does not build."}
    return {k: {"description": v, "prompt": read(f"roles/{k}.md"), "tools": ["Read", "Grep", "Glob"], "model": "inherit"} for k, v in d.items()}

def environment():
    """Everything the program in the box can see. No API key. The token is removed from shell commands by the scrub."""
    return {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/home/build", "USER": "build", "SHELL": "/bin/bash", "LANG": "C.UTF-8", "TZ": "UTC", "TERM": "dumb",
        "CLAUDE_CODE_OAUTH_TOKEN": TOKEN.read_text().strip(), "CLAUDE_CONFIG_DIR": "/home/build/config",
        "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "1", "HTTPS_PROXY": "http://127.0.0.1:3128", "HTTP_PROXY": "http://127.0.0.1:3128",
        "DISABLE_UPDATES": "1", "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", "CLAUDE_CODE_DISABLE_BUNDLED_SKILLS": "1", "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
        "CLAUDE_CODE_DISABLE_MODEL_ACCESS_FALLBACK": "1", "CLAUDE_CODE_DISABLE_REFUSAL_FALLBACK": "1", "PYTHONDONTWRITEBYTECODE": "1"}

def claude_args(version, prompt, session, resume):
    tools = TOOLS + (["Agent"] if version == "team" else [])
    allow = TOOLS + (["Agent(cfo)", "Agent(cmo)"] if version == "team" else [])
    a = ["/opt/claude", "-p", prompt, "--model", MODEL, "--effort", EFFORT, "--output-format", "stream-json", "--verbose", "--forward-subagent-text",
         "--append-system-prompt-file", "/run/build/system.md", "--tools", ",".join(tools), "--allowedTools", ",".join(allow),
         "--disallowedTools", "WebSearch,WebFetch,mcp__*,Read(//proc/**)", "--permission-mode", "dontAsk", "--permission-prompts", "none",
         "--setting-sources", "user", "--strict-mcp-config", "--disable-slash-commands"]
    if version == "team": a += ["--agents", "/run/build/agents.json"]
    return a + (["--resume", session] if resume else ["--session-id", session])

def session(att, version, prompt, sid, resume, seconds, log, t0):
    """One run of claude in the box. Every line of output is kept with its time. Returns what happened."""
    r = {"timeout": False, "overage": False, "limit": None, "retry_wait": 0.0, "api_error": None, "result": None, "exit": None, "killed": None}
    p = subprocess.Popen(build_box(att, claude_args(version, prompt, sid, resume)), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=(att / "stderr.txt").open("ab"), env=environment(), start_new_session=True)
    def stop(why):
        if p.poll() is None: r["killed"] = r["killed"] or why; os.killpg(p.pid, signal.SIGKILL)
    def too_long(): r["timeout"] = True; stop("30 minutes")
    timer = threading.Timer(max(seconds, 1), too_long); timer.start()
    try:
        for raw in p.stdout:
            line = raw.decode("utf-8", "replace").strip()
            try: e = json.loads(line)
            except ValueError: e = {"type": "not_json", "text": line[:2000]}
            draft = (att / "build/result/make.py").exists()
            answers = [(att / f"build/answers-{n}.md").exists() for n in (1, 2)]
            log.write(json.dumps({"t": round(time.time() - t0, 1), "draft": draft, "answers": answers, "e": e}, ensure_ascii=False) + "\n"); log.flush()
            kind = e.get("type")
            if kind == "rate_limit_event":
                i = e.get("rate_limit_info", {})
                if i.get("status") == "rejected": r["limit"] = i.get("resetsAt") or 0
                if i.get("isUsingOverage"): r["overage"] = True; r["limit"] = i.get("resetsAt") or 0; stop("paid extra usage would be used")
            elif kind == "system" and e.get("subtype") == "api_retry": r["retry_wait"] += (e.get("retry_delay_ms") or 0) / 1000
            elif kind == "assistant" and e.get("error") and not e.get("parent_tool_use_id"): r["api_error"] = str(e["error"])
            elif kind == "result": r["result"] = e
        r["exit"] = p.wait()
    finally: timer.cancel(); stop("runner stopped")
    return r

def not_its_fault(s):
    """Why a build must be repeated: usage limit, network or service error. None when the end of the build counts."""
    if s["overage"]: return "usage limit (extra usage refused)"
    res = s["result"] or {}
    failed = s["result"] is None or res.get("is_error")
    text = str(res.get("result", ""))
    if failed and not s["timeout"]:
        if s["limit"] is not None or s["api_error"] in ("rate_limit", "billing_error") or re.search(r"hit your .*limit", text): return "usage limit"
        if s["api_error"] in ("authentication_failed", "oauth_org_not_allowed", "account_on_hold", "overloaded", "server_error", "model_not_found", "unknown"): return "service: " + s["api_error"]
        if res.get("api_error_status") in (401, 403, 408, 429, 500, 502, 503, 504, 529): return f"service: {res['api_error_status']}"
        if re.search(r"(?i)connection error|unable to connect|ECONN|ETIMEDOUT|socket hang up", text): return "network"
        if s["result"] is None: return "runner or program stopped without a result"
    if s["timeout"] and s["retry_wait"] > RETRY_WAIT: return "network or service: long waiting"
    return None

def measure(log):
    """Tokens, cost, models and advisers, from the kept transcript."""
    m = {"tokens": None, "cost_estimate_usd": None, "models": [], "tokens_source": None, "advisers": [], "agent_calls_other": 0, "checklist_answered": {"before building": False, "on the draft": False}}
    seen, calls, last = {}, {}, None
    for x in map(json.loads, log.open(encoding="utf-8")):
        e = x["e"]; msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        if e.get("type") == "result": last = e
        if x["answers"][0] and not x["draft"]: m["checklist_answered"]["before building"] = True
        if x["answers"][1] and x["draft"]: m["checklist_answered"]["on the draft"] = True
        if e.get("type") == "assistant" and msg.get("id"):
            seen[msg["id"]] = (msg.get("model"), msg.get("usage") or {})
        for b in msg.get("content") or []:
            if not isinstance(b, dict): continue
            if b.get("type") == "tool_use" and b.get("name") == "Agent":
                who = (b.get("input") or {}).get("subagent_type")
                if who in ("cfo", "cmo"): calls[b["id"]] = {"who": who, "minute": round(x["t"] / 60, 1), "when": "on the draft" if x["draft"] else "before building", "answered": False}
                else: m["agent_calls_other"] += 1
            if b.get("type") == "tool_result" and b.get("tool_use_id") in calls: calls[b["tool_use_id"]]["answered"] = not b.get("is_error")
    names = ("input", "output", "cache_read", "cache_write")
    m["models"] = sorted({a for a, _ in seen.values() if a})
    if last and last.get("modelUsage"):
        u = last["modelUsage"]; m["tokens_source"] = "result of Claude Code"
        m["tokens"] = dict(zip(names, (sum(v.get(k, 0) for v in u.values()) for k in ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"))))
        m["models"] = sorted(set(m["models"]) | set(u)); m["cost_estimate_usd"] = round(last.get("total_cost_usd") or 0, 4)
    elif seen:
        m["tokens_source"] = "added up from messages, output is too low"
        m["tokens"] = dict(zip(names, (sum(u.get(k) or 0 for _, u in seen.values()) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))))
    m["advisers"] = list(calls.values())
    m["advisers_asked"] = {f"{w} {t}": any(c["who"] == w and c["when"] == t and c["answered"] for c in calls.values()) for w in ("cfo", "cmo") for t in ("before building", "on the draft")}
    return m

def check(att, s, request, side):
    """Runs make.py again in a box without network and scores what it wrote."""
    d = att / f"check-{side}"; shutil.rmtree(d, ignore_errors=True); (d / "out").mkdir(parents=True)
    if not (att / "build/result/make.py").is_file(): return {"right": False, "problems": ["no result/make.py"]}
    shutil.copytree(att / "build/result", d / "result", symlinks=True)
    data = d / "data"; shutil.copytree(s[f"data_{side}"], data); shutil.copy(REPO / "roles/data-guide.md", data / "data-guide.md")
    try:
        p = subprocess.run(test_box(d, d / "result", data, d / "out"), capture_output=True, text=True, errors="replace", timeout=180,
                           env={"PATH": "/usr/bin:/bin", "HOME": "/home/build", "LANG": "C.UTF-8", "TZ": "UTC", "PYTHONDONTWRITEBYTECODE": "1"})
        (d / "output.txt").write_text(p.stdout[-20000:] + p.stderr[-20000:])
        if p.returncode: return {"right": False, "problems": [f"make.py ended with {p.returncode}: {p.stderr.strip()[-300:]}"]}
    except subprocess.TimeoutExpired: return {"right": False, "problems": ["make.py took more than 3 minutes"]}
    if any((d / "out" / f).is_symlink() for f in ("index.html", "facts.json")): return {"right": False, "problems": ["the result is a link"]}
    p = subprocess.run([sys.executable, "-I", REPO / "score/score.py", "--truth", s[f"truth_{side}"], "--request", request, "--out", d / "out"], capture_output=True, text=True)
    if not p.stdout.strip(): raise RuntimeError("score.py failed: " + p.stderr[-500:])
    return json.loads(p.stdout)

def count_questions(f):
    if not f.is_file(): return 0
    t = f.read_text(encoding="utf-8", errors="replace")
    return len(re.findall(r"(?m)^\s*(?:\d+[.)]|[-*])\s+\S", t)) or t.count("?") or 1

def attempt(att, s, request, version):
    for d in ("build", "config", "run"): (att / d).mkdir(parents=True)
    shutil.copytree(s["data_a"], att / "build/data"); shutil.copy(REPO / "roles/data-guide.md", att / "build/data/data-guide.md")
    shutil.copy(REPO / "roles/house-rules.md", att / "build/house-rules.md")
    (att / "run/system.md").write_text(system_text(version))
    if version == "team": (att / "run/agents.json").write_text(json.dumps(agents()))
    q, sid, proxy, t0 = s["requests"][request], str(uuid.uuid4()), Proxy(att / "run/proxy.sock"), time.time()
    r = {"request": request, "version": version, "started": now(), "session": sid, "questions": 0, "resumed": False}
    with (att / "transcript.jsonl").open("w", encoding="utf-8") as log:
        x = session(att, version, q["text"], sid, False, LIMIT, log, t0); used = time.time() - t0
        why = not_its_fault(x); asked = att / "build/questions.md"
        r["questions"] = count_questions(asked)
        if q["answer"] and not why and not x["timeout"] and asked.is_file() and not (att / "build/result/make.py").exists():
            r["resumed"] = True; shutil.copy(asked, att / "questions-1.md")
            x = session(att, version, q["answer"], sid, True, LIMIT - used, log, t0); why = not_its_fault(x)
    r["minutes"] = round((time.time() - t0) / 60, 2); proxy.close()
    r.update(timeout=x["timeout"], exit=x["exit"], killed=x["killed"], not_its_fault=why, limit_resets=x["limit"], retry_wait_seconds=round(x["retry_wait"]),
             end=(x["result"] or {}).get("subtype"), permission_denials=len((x["result"] or {}).get("permission_denials") or []), network=proxy.log)
    r.update(measure(att / "transcript.jsonl"))
    r["other_model_used"] = any(not m.startswith(MODEL) for m in r["models"])
    tok = TOKEN.read_bytes().strip(); r["token_found_in"] = []
    for f in att.rglob("*"):
        if f.is_file() and not f.is_symlink() and tok in f.read_bytes():
            r["token_found_in"].append(str(f.relative_to(att))); f.write_bytes(f.read_bytes().replace(tok, b"[REMOVED]"))
    return r

def build(s, request, version, out):
    """Repeats a build only when its failure was not its own fault. Every attempt is kept."""
    out = pathlib.Path(out).resolve(); out.mkdir(parents=True, exist_ok=True); done = out / "record.json"
    if done.exists(): return json.loads(done.read_text())
    n = 1 + max([int(p.name.split("-")[1]) for p in out.glob("attempt-*")] or [0])
    while n <= MAX_ATTEMPTS:
        att = out / f"attempt-{n}"
        r = attempt(att, s, request, version); r["attempt"] = n
        if r["not_its_fault"]:
            (att / "attempt.json").write_text(json.dumps(r, indent=1))
            wait = 120 * n
            if "limit" in r["not_its_fault"]: wait = max(60, r["limit_resets"] + 90 - time.time()) if r["limit_resets"] else 1800
            say(f"{request} {version}: repeat, {r['not_its_fault']}; waiting {round(wait / 60)} minutes"); time.sleep(wait); n += 1; continue
        r["scores"] = {k: check(att, s, request, k) for k in ("a", "b")}
        r["right"] = not r["timeout"] and all(v["right"] for v in r["scores"].values())
        (att / "attempt.json").write_text(json.dumps(r, indent=1)); done.write_text(json.dumps(r, indent=1)); return r
    raise RuntimeError(f"{request} {version}: {MAX_ATTEMPTS} attempts failed for reasons outside the build")

def say(t): print(now(), t, flush=True)

def make_order(seed):
    rnd, res = random.Random(seed), []
    for k in (1, 2):
        block = [[q, v] for q in ("R1", "R2", "R3", "R4") for v in VERSIONS]; rnd.shuffle(block)
        res += [{"nr": len(res) + i + 1, "round": k, "request": q, "version": v} for i, (q, v) in enumerate(block)]
    return res

if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("what", choices=("one", "all", "order"))
    for x in ("set", "request", "version", "out", "order"): a.add_argument("--" + x)
    a.add_argument("--seed", type=int); a = a.parse_args()
    if a.what == "order":
        rows = ",\n ".join(json.dumps(x) for x in make_order(a.seed)); print(f'{{"seed": {a.seed}, "builds": [\n {rows}\n]}}'); sys.exit()
    if os.environ.get("ANTHROPIC_API_KEY"): sys.exit("ANTHROPIC_API_KEY is set. Stopped.")
    lock = (HOME / "private/runner.lock").open("w"); fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)   # one build at a time
    s = json.loads(pathlib.Path(a.set).read_text())
    todo = [{"request": a.request, "version": a.version, "out": a.out}] if a.what == "one" else \
           [{**b, "out": f"{a.out}/{b['nr']:02d}-{b['request']}-{b['version']}"} for b in json.loads(pathlib.Path(a.order).read_text())["builds"]]
    for i, b in enumerate(todo, 1):
        r = build(s, b["request"], b["version"], b["out"])
        say(f"{i}/{len(todo)} done, {r['minutes']} minutes" + (f", right: {r['right']}" if a.what == "one" else ""))
