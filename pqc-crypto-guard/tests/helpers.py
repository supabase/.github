"""Shared test helpers: build a throwaway git repo and run the real scanner on it."""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCANNER = os.path.join(ROOT, "scripts", "pqc_scan.py")
POLICY = os.path.join(ROOT, "policy", "policy.json")

def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                           "-c", "commit.gpgsign=false", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Scan:
    def __init__(self, returncode, outputs, report, stdout):
        self.rc, self.outputs, self.report, self.stdout = returncode, outputs, report, stdout

    @property
    def rules(self):
        return {l.split("|")[2].strip() for l in self.report.splitlines() if l.startswith("| ") and "PQC-" in l}


def scan(files):
    """Commit `files` ({path: text}) on top of an empty base and scan the diff."""
    with tempfile.TemporaryDirectory() as d:
        git(d, "init", "-q", "-b", "main")
        git(d, "commit", "-q", "--allow-empty", "-m", "base")
        base = git(d, "rev-parse", "HEAD")
        for path, text in files.items():
            full = os.path.join(d, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(text)
        git(d, "add", "-A")
        git(d, "commit", "-q", "-m", "head")
        head = git(d, "rev-parse", "HEAD")
        out_file, report = os.path.join(d, "gh_output"), os.path.join(d, "report.md")
        env = dict(os.environ, GITHUB_OUTPUT=out_file)
        p = subprocess.run([sys.executable, "-I", SCANNER, "--base", base, "--head", head,
                            "--policy", POLICY, "--report", report],
                           cwd=d, env=env, capture_output=True, text=True)
        outputs, rep = {}, ""
        if os.path.exists(out_file):
            with open(out_file) as f:
                outputs = dict(l.split("=", 1) for l in f.read().splitlines())
        if os.path.exists(report):
            with open(report) as f:
                rep = f.read()
        return Scan(p.returncode, outputs, rep, p.stdout)
