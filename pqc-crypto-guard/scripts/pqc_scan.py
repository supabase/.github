#!/usr/bin/env python3
"""Scan a PR diff for newly added/modified non-PQC, non-hybrid cryptography.

Quiet by default: prints nothing and writes no report when there are no findings or exemptions.
Exit codes: 0 clean/warn-only, 1 blocking findings, 2 scanner error (fail closed).
Writes blocks/warns/exempted counts to $GITHUB_OUTPUT when set. Stdlib only.
"""
import argparse, json, os, re, subprocess, sys

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
# Flags that stop repo config (.gitattributes -diff, textconv, ext diff) from hiding lines.
GIT = ["git", "-c", "core.quotePath=false", "-c", "diff.noprefix=false"]
DIFF_FLAGS = ["--text", "--no-ext-diff", "--no-textconv", "--no-color", "-U0", "--no-renames"]


def run(args):
    return subprocess.run(args, capture_output=True, check=True).stdout.decode("utf-8", "replace")


def changed_files(base, head):
    out = subprocess.run(GIT + ["diff", "--name-only", "-z", "--no-renames", "--diff-filter=AM",
                                f"{base}...{head}"], capture_output=True, check=True).stdout
    return [p.decode("utf-8", "replace") for p in out.split(b"\0") if p]


def added_lines(base, head, path):
    """Yield (lineno, text, prev_added_text) for added lines of one file (path passed after --)."""
    out = run(GIT + ["diff"] + DIFF_FLAGS + [f"{base}...{head}", "--", path])
    if re.search(r"^Binary files .* differ$", out, re.M):
        raise RuntimeError(f"cannot scan {path!r}: git reports it as binary")
    ln, prev = 0, ""
    for raw in out.splitlines():
        if (m := HUNK.match(raw)):
            ln, prev = int(m.group(1)), ""
        elif raw.startswith("+") and not raw.startswith("+++ "):
            yield ln, raw[1:], prev
            prev, ln = raw[1:], ln + 1


def set_outputs(**kv):
    p = os.environ.get("GITHUB_OUTPUT")
    if p:
        with open(p, "a") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", required=True)
    ap.add_argument("--policy", required=True)
    ap.add_argument("--report", default="pqc-report.md")
    ap.add_argument("--exclude-self", action="store_true",
                    help="skip the guard's own policy/scripts (set only in the repo that hosts them)")
    a = ap.parse_args()

    pol = json.load(open(a.policy))
    excl = [re.compile(p) for p in pol["exclude_paths"]]
    if a.exclude_self:
        excl.append(re.compile(r"^pqc-crypto-guard/"))
    rules = [(r, re.compile(r["pattern"], re.I)) for r in pol["rules"]]
    hybrid = re.compile(pol["hybrid_or_pqc_markers"], re.I)
    marker = pol["exempt_marker"]

    findings, exempts = [], []
    try:
        for path in changed_files(a.base, a.head):
            if any(e.search(path) for e in excl):
                continue
            for ln, text, prev in added_lines(a.base, a.head, path):
                for rule, rx in rules:
                    if rule.get("only_path") and not re.search(rule["only_path"], path, re.I):
                        continue
                    if not rx.search(text):
                        continue
                    # Hybrid/PQC token only excuses key-exchange/signature rules, never broken primitives.
                    if rule.get("hybrid_suppresses") and hybrid.search(text):
                        continue
                    if (rule.get("allow_path") and re.search(rule["allow_path"], path)) or \
                       (rule.get("allow_line") and re.search(rule["allow_line"], text)):
                        continue
                    if marker in text or marker in prev:
                        reason = (text if marker in text else prev).split(marker, 1)[1].strip()[:120]
                        exempts.append((rule["id"], path, ln, reason))
                        continue
                    findings.append((rule, path, ln, text.strip()[:160]))
    except Exception as e:  # fail closed: an unscannable PR must not pass silently
        print(f"::error title=PQC guard error::{e}")
        set_outputs(blocks=0, warns=0, exempted=0, error=1)
        sys.exit(2)

    blocks = [f for f in findings if f[0]["severity"] == "block"]
    warns = [f for f in findings if f[0]["severity"] == "warn"]
    set_outputs(blocks=len(blocks), warns=len(warns), exempted=len(exempts), error=0)

    if not findings and not exempts:
        return  # silent

    for r, p, ln, _ in findings:
        lvl = "error" if r["severity"] == "block" else "warning"
        print(f"::{lvl} file={p},line={ln},title={r['id']} {r['category']}::{r['message']} {r['recommend']}")

    lines = ["<!-- pqc-crypto-guard -->",
             f"## {'🚫' if blocks else '⚠️'} PQC crypto guard: {len(blocks)} blocking, {len(warns)} warning", ""]
    if findings:
        lines += ["Cryptography added or changed in this PR is not hybrid/PQC-aligned "
                  "(NSA CNSA 2.0 guidance).", "",
                  "| Sev | Rule | Location | Line | Recommended |", "|---|---|---|---|---|"]
        for r, p, ln, t in blocks + warns:
            t = t.replace("|", "\\|").replace("`", "'")
            lines.append(f"| {r['severity']} | {r['id']} | `{p}:{ln}` | `{t}` | {r['recommend']} |")
        lines += ["", f"To exempt a line: add `{marker} <reason> <ticket>` on or above it."]
    if exempts:
        lines += ["", f"**Exemptions in this PR ({len(exempts)})** (Security should review):", ""]
        lines += [f"- `{p}:{ln}` {rid}: {why or '(no reason given)'}" for rid, p, ln, why in exempts]
    open(a.report, "w").write("\n".join(lines) + "\n")
    sys.exit(1 if blocks else 0)


if __name__ == "__main__":
    main()
