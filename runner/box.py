"""The closed box (bubblewrap) and the one door to the network."""
import os, pathlib, socket, threading

HOME = pathlib.Path.home()
REPO = pathlib.Path(__file__).resolve().parent.parent
CLAUDE = HOME / ".local/share/builder-claude/claude-2.1.358"
SOCAT = CLAUDE.parent / "socat"     # the credential scrub of Claude Code needs it; it is not installed on this machine
ALLOWED = {"api.anthropic.com:443"}
NICE = ["nice", "-n", "15", "ionice", "-c", "3"]

def base(etc):
    """System programs only. No home folder, no /usr/local, no real /etc, no network."""
    etc = pathlib.Path(etc); etc.mkdir(parents=True, exist_ok=True)
    (etc / "passwd").write_text(f"build:x:{os.getuid()}:{os.getgid()}::/home/build:/bin/bash\n")
    (etc / "group").write_text(f"build:x:{os.getgid()}:\n")
    (etc / "hosts").write_text("127.0.0.1 localhost\n")
    a = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--hostname", "build", "--cap-drop", "ALL",
         "--ro-bind", "/usr", "/usr", "--tmpfs", "/usr/local", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib", "--symlink", "usr/sbin", "/sbin"]
    if os.path.isdir("/usr/lib64"): a += ["--symlink", "usr/lib64", "/lib64"]
    for p in ("/etc/ssl/certs", "/etc/ld.so.cache", "/etc/alternatives", "/etc/python3.12"):
        if os.path.exists(p): a += ["--ro-bind", p, p]
    for f in ("passwd", "group", "hosts"): a += ["--ro-bind", str(etc / f), f"/etc/{f}"]
    return a + ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/home/build"]

def build_box(att, claude_args, extra=()):
    """att: the folder of this attempt, with build/, config/ and run/ (proxy socket, prompt files)."""
    return NICE + base(att / "etc") + [
        "--bind", str(att / "build"), "/home/build/work", "--bind", str(att / "config"), "/home/build/config",
        "--ro-bind", str(att / "run"), "/run/build", "--ro-bind", str(CLAUDE), "/opt/claude", "--ro-bind", str(SOCAT), "/usr/local/bin/socat",
        "--ro-bind", str(REPO / "runner/inner.py"), "/opt/inner.py", *extra,
        "--chdir", "/home/build/work", "python3", "-I", "/opt/inner.py", *claude_args]

def test_box(tmp, result, data, out):
    """For running make.py after the build: no network at all, data cannot be changed."""
    return NICE + base(tmp / "etc") + [
        "--bind", str(result), "/work/result", "--ro-bind", str(data), "/work/data", "--bind", str(out), "/work/out",
        "--chdir", "/work", "python3", "result/make.py", "--data", "data", "--out", "out"]

class Proxy:
    """CONNECT proxy on a socket file. Allows only the hosts in ALLOWED and writes down what was asked."""
    def __init__(self, path):
        self.path = str(path); self.log = {}
        pathlib.Path(path).unlink(missing_ok=True)
        # the path of a socket file may be at most 107 characters, so bind through a short name
        self.srv = socket.socket(socket.AF_UNIX); d = os.open(os.path.dirname(self.path), os.O_DIRECTORY)
        self.srv.bind(f"/proc/self/fd/{d}/{os.path.basename(self.path)}"); os.close(d)
        self.srv.listen(64); threading.Thread(target=self._loop, daemon=True).start()
    def _loop(self):
        while True:
            try: c, _ = self.srv.accept()
            except OSError: return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()
    def _one(self, c):
        try:
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 16384:
                d = c.recv(4096)
                if not d: c.close(); return
                head += d
            first = head.split(b"\r\n", 1)[0].decode("latin1").split(" "); target = first[1] if len(first) > 1 else "?"
            ok = first[0] == "CONNECT" and target in ALLOWED
            k = ("allowed " if ok else "refused ") + target[:200]; self.log[k] = self.log.get(k, 0) + 1
            if not ok: c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n"); c.close(); return
            h, p = target.split(":"); u = socket.create_connection((h, int(p)), 30); u.settimeout(None)
            c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
        except OSError:
            self.log["connection error"] = self.log.get("connection error", 0) + 1; c.close(); return
        def pump(a, b):
            try:
                while d := a.recv(65536): b.sendall(d)
            except OSError: pass
            try: b.shutdown(socket.SHUT_WR)
            except OSError: pass
        t = threading.Thread(target=pump, args=(c, u), daemon=True); t.start(); pump(u, c); t.join(); c.close(); u.close()
    def close(self): self.srv.close()
