# PQC crypto guard

A pull request check that flags cryptography added or changed in a PR when the cryptography is not post-quantum (PQC) or hybrid. It blocks the PR on primitives with no approved path and warns on classical algorithms that are only acceptable as an interim step.

The rules follow NSA CSA PP-26-4956 (December 2026). Its appendix lists CNSA 2.0 (ML-KEM-1024, ML-DSA-87, LMS/XMSS, AES-256, SHA-384/512) as the target and CNSA 1.0 (RSA and DH at 3072 bits or more, ECDH/ECDSA on P-384 only) as the interim set. Hybrid key exchange follows IETF RFC 10024. NSA writes this guidance for National Security Systems; here it is an org standard, not a legal requirement.

It lives in `supabase/.github` and is meant to run on every repo through an org ruleset (see Rollout).

## How the workflow runs

1. `.github/workflows/pqc-crypto-guard.yml` runs on every `pull_request`.
2. It checks out the PR with full history, then checks out the scanner and policy from `supabase/.github` `main`, never from the PR. A PR in another repo cannot change the rules it is judged by.
3. `pqc-crypto-guard/scripts/pqc_scan.py` diffs the PR against its merge base and scans added lines only, so existing code is never flagged.
4. The scanner prints one GitHub annotation per finding, writes `blocks`, `warns` and `exempted` counts to `$GITHUB_OUTPUT`, and exits 1 on any blocking finding.
5. A final step comments and labels, but only when a finding needs reporting.

| PR contents | Check | Comment | Label |
|---|---|---|---|
| Clean | pass | none | none |
| Warnings only | pass | yes | none |
| Any blocking finding | fail | yes | `pqc-crypto-blocked` |
| Only a `pqc-exempt:` line | pass | none | none |

When a PR goes from findings to clean, the old bot comment and label are removed. The cleanup deletes only `github-actions[bot]` comments that carry the guard's marker.

## How the scanner works

The scanner uses only the Python standard library. For each changed file it runs `git diff` with `--text --no-ext-diff --no-textconv` and `core.quotePath=false`, so a `.gitattributes` `-diff` entry, a textconv filter or an unusual filename cannot hide lines from it.

- Rules live in `pqc-crypto-guard/policy/policy.json`. Each rule has an id, a severity, a regex and a recommended replacement.
- A hybrid or PQC token on the same line (for example `X25519MLKEM768` or `ML-DSA`) excuses the key exchange and signature rules only (PQC-002, 003, 006, 008). It never excuses a broken primitive, so `md5(x) // ml-kem later` still blocks.
- A line carrying `pqc-exempt: <reason> <ticket>`, or following one, is skipped and listed in the report for Security to review.
- A scanner error exits 2 and fails the check. An unscannable PR does not pass silently.
- `exclude_paths` skips lockfiles, `node_modules`, root-level `vendor/` and `third_party/`, and binary extensions. Nested `vendor/` directories are still scanned.

### Rules

| Rule | Severity | Matches |
|---|---|---|
| PQC-001 | block | MD5, SHA-1, RC4, 3DES, Blowfish, AES-ECB, DSA |
| PQC-002 | block | X25519 or X448 alone, DH groups of 2048 bits or less (modp, IKE groups 22 to 24) |
| PQC-003 | block | Ed25519, Ed448, EdDSA, Curve25519, secp256k1, Brainpool, BLS12-381, pairing-based schemes |
| PQC-004 | block | RSA below 3072 bits |
| PQC-005 | block | SSLv2, SSLv3, TLS 1.0, TLS 1.1 |
| PQC-008 | block | P-256 (ES256, secp256r1, prime256v1); WebAuthn and passkey code is exempt |
| PQC-006 | warn | RSA, ECDH, ECDSA, P-384, P-521, ES384, RS/PS signatures (CNSA 1.0 interim) |
| PQC-D01 | block | Dependency manifests adding libraries for non-approved primitives (NaCl, Edwards and Montgomery curves, pairing curves, legacy hashes, pycrypto) |
| PQC-D02 | warn | Dependency manifests adding general classical crypto libraries (cryptography, jsonwebtoken, node-forge, golang.org/x/crypto, ...) |
| PQC-011 | warn | PGP/GPG: armored `-----BEGIN PGP ...-----` blocks, `gpg`/`gnupg`/`openpgp`, `pgp_sym_encrypt` and friends |
| PQC-007 | warn | TLS 1.2 |
| PQC-010 | warn | AES-128, AES-192, SHA-256, SHA-224, HMAC-SHA256 |

PQC-006 stays at warn because the NSA document permits CNSA 1.0 as an interim step. Change its `severity` to `block` in `policy.json` to require PQC or hybrid everywhere. That would hit JWT and TLS code on day one.

## Validation

Before moving here, the guard ran against demo PRs in the scratchpad repo `supabase/patrick.knight-scratchpad`: four demo PRs and one smoke-test PR.

| PR | Contents | Result |
|---|---|---|
| [#1](https://github.com/supabase/patrick.knight-scratchpad/pull/1) | First smoke test: md5, ES256, aes-128, a hybrid group and aes-256, then a fix commit | First push failed with 2 blocking and 1 warning, labeled and commented. After the fix commit it passed and the comment and label were removed. |
| [#2](https://github.com/supabase/patrick.knight-scratchpad/pull/2) | Every blocking rule: PQC-001 to 005 and 008 | Failed with 30 blocking and 5 warning findings, label applied, one comment. |
| [#3](https://github.com/supabase/patrick.knight-scratchpad/pull/3) | Every warning rule: PQC-006, 007 and 010 | Passed with 12 warnings and one comment, no label. |
| [#4](https://github.com/supabase/patrick.knight-scratchpad/pull/4) | Approved algorithms, the WebAuthn carve-out, and one `pqc-exempt` marker | Passed with no comment and no label. The exemption is recorded in the report only. |
| [#5](https://github.com/supabase/patrick.knight-scratchpad/pull/5) | Six attempts to hide weak crypto from the scanner | Failed with 6 blocking findings, one per file. |

The six attempts in PR #5 are a `.gitattributes` `* -diff` entry, a tab in a filename, a non-ASCII filename, a hybrid keyword in a comment next to MD5, a nested `vendor/` directory, and a repo-local `.github/pqc/` path. Each was caught.

## Tests

The tests in `pqc-crypto-guard/tests/` build a throwaway git repo per case and run the real scanner on it. `test_pgp_gpg.py` covers PGP/GPG detection (armored messages and keys, `gpg` CLI, pgcrypto), GPG key algorithm names (`ed25519`, `cv25519`, `nistp256` block; `nistp521` warns), the hybrid and `pqc-exempt:` carve-outs, and false-positive guards. `test_dependency_manifests.py` covers PQC-D01/D02, lockfile exclusion and manifest exemptions. The `PQC Crypto Guard Tests` workflow runs them on any PR that touches the guard or a workflow.

```sh
python3 -m unittest discover -s pqc-crypto-guard/tests -v
```

## Dependency manifests and the workflow lockfile

Rules PQC-D01 and PQC-D02 use a per-rule `only_path` regex so they run only on manifests (`package.json`, `requirements*.txt`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `Gemfile`, `pom.xml` and similar). JSON has no comments, so exempt a `package.json` dependency with a `"//": "pqc-exempt: <reason> <ticket>"` key on the line above it.

Workflow actions are pinned with a [dependency lockfile](https://docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles). Run `gh extension install github/gh-actions-lock`, then `gh actions-lock .github/workflows/<file>.yml` after any change to that workflow's `uses:` lines, and commit `.github/workflows/actions.lock`. Only the guard's two workflows are onboarded; other workflows in this repo are not. Do not edit it by hand. The tool rewrites `uses:` to a version tag and pins the commit in the lockfile. The `lockfile` job in `PQC Crypto Guard Tests` runs `gh actions-lock --verify` on those two workflows. `actions.lock` is excluded from the scan because it records commits as `sha1-<hex>`, which would match the SHA-1 rule.

## Run it locally

```sh
python3 pqc-crypto-guard/scripts/pqc_scan.py \
  --base <base-sha> --head <head-sha> \
  --policy pqc-crypto-guard/policy/policy.json \
  --report /tmp/pqc-report.md
```

Exit code 0 means clean or warnings only, 1 means blocking findings, 2 means a scanner error. A clean run prints nothing and writes no report.

## Rollout

1. Merge this change. Nothing runs org-wide yet.
2. Create an org ruleset with the **Require workflows to pass** rule pointing at `.github/workflows/pqc-crypto-guard.yml` in this repo, targeting all repos, with enforcement status **Evaluate**. Results appear in rule insights and do not block merges. See [ruleset enforcement statuses](https://docs.github.com/en/enterprise-cloud@latest/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets#using-ruleset-enforcement-statuses).
3. Pin the scanner checkout in the workflow to the merge commit SHA, and point the ruleset at the same commit.
4. On Monday 2027-01-18, the first working Monday after Supafest, change the enforcement status to **Active**.

## Known gaps

- Fork PRs get a read-only token, so the comment and label steps are expected to fail without failing the job. The scan result still decides the check. This has not been run on GitHub.
- Merge queues and `workflow_call` from another repo have not been run on GitHub.
- The `--exclude-self` path, which skips the guard's own files, has not run in this repo yet.
- The scanner checkout tracks `main` until step 3 of the rollout. Whoever can push to `main` here controls the check in every repo, so protect it (below).
- Matching is regex-based, so a comment that mentions an algorithm by name can produce a false positive.
- Dependency manifests are scanned for direct additions (PQC-D01/D02). Lockfiles and transitive dependencies are not, because lockfiles are excluded as too noisy.
- Exemptions are self-service until Security reviews them.
- `.github/CODEOWNERS` assigns `@supabase/security` to `pqc-crypto-guard/` and `.github/workflows/`, because merges here run on every repo. It only takes effect once branch protection on `main` requires review from code owners. That setting is not part of this change.
