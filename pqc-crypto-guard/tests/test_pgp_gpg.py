#!/usr/bin/env python3
"""End-to-end tests for PGP/GPG detection (PQC-011 plus the GPG curve names).

Each test builds a throwaway git repo, commits a file on a branch, and runs the real
scanner against base...head, exactly as the workflow does. Stdlib only.
Run: python3 -m unittest discover -s pqc-crypto-guard/tests -v
"""
import json
import unittest

from helpers import POLICY, scan

ARMOR = "-----BEGIN PGP MESSAGE-----"


class PgpGpgPolicy(unittest.TestCase):
    def test_policy_is_valid_and_has_rule(self):
        with open(POLICY) as f:
            pol = json.load(f)
        rule = next(r for r in pol["rules"] if r["id"] == "PQC-011")
        self.assertEqual(rule["severity"], "warn")
        self.assertEqual(rule["category"], "pgp-gpg")


class PgpGpgDetection(unittest.TestCase):
    def assert_warns(self, files, rule="PQC-011"):
        s = scan(files)
        self.assertEqual(s.rc, 0, s.stdout + s.report)          # warn only: check passes
        self.assertEqual(s.outputs.get("blocks"), "0")
        self.assertGreaterEqual(int(s.outputs["warns"]), 1)
        self.assertIn(rule, s.rules)
        return s

    def test_armored_message_in_config(self):
        # The Salt pillar case from the thread: encrypted values committed as armored PGP.
        self.assert_warns({"pillar/common.sls": f"secret: |\n  {ARMOR}\n  hQEMA...\n"})

    def test_armored_key_blocks_and_signature(self):
        for kind in ("PUBLIC KEY BLOCK", "PRIVATE KEY BLOCK", "SIGNATURE", "SIGNED MESSAGE"):
            with self.subTest(kind=kind):
                self.assert_warns({"k.asc": f"-----BEGIN PGP {kind}-----\n"})

    def test_gpg_cli_usage(self):
        for line in ("gpg --encrypt -r ops@example.com file",
                     "gpg2 --decrypt secrets.gpg",
                     "apt-get install -y gnupg",
                     "import openpgp from 'openpgp'",
                     "# decrypt with PGP"):
            with self.subTest(line=line):
                self.assert_warns({"run.sh": line + "\n"})

    def test_armored_block_reports_once_on_begin_line(self):
        # BEGIN and END lines used to both warn, doubling the comment noise.
        s = self.assert_warns({"a.sls": f"x: |\n  {ARMOR}\n  hQEMA\n  -----END PGP MESSAGE-----\n"})
        self.assertEqual(s.outputs.get("warns"), "1")
        self.assertIn("a.sls:2", s.report)
        self.assertNotIn("a.sls:4", s.report)

    def test_postgres_pgcrypto(self):
        self.assert_warns({"m.sql": "select pgp_sym_encrypt('x', 'k');\nselect pgp_pub_decrypt(a, b);\n"})

    def test_hybrid_marker_suppresses(self):
        s = scan({"notes.md": "gpg with ML-KEM hybrid keys\n"})
        self.assertEqual((s.rc, s.stdout, s.report), (0, "", ""))

    def test_exempt_marker_for_legacy_gpg22(self):
        s = scan({"run.sh": "# pqc-exempt: ubuntu 20.04 needs v2.2 SEC-123\ngpg --decrypt f.gpg\n"})
        self.assertEqual(s.rc, 0)
        self.assertEqual(s.outputs.get("warns"), "0")
        self.assertEqual(s.outputs.get("exempted"), "1")
        self.assertIn("SEC-123", s.report)

    def test_unrelated_words_do_not_match(self):
        # \bpgp\b / \bgpg\b must not fire inside identifiers or on look-alikes.
        s = scan({"a.txt": "mygpgfile pgpool gpgsomething\nplain text\n"})
        self.assertEqual((s.rc, s.stdout, s.report), (0, "", ""))

    def test_clean_pr_is_silent(self):
        s = scan({"a.txt": "hello world\n"})
        self.assertEqual((s.rc, s.stdout, s.report), (0, "", ""))
        self.assertEqual(s.outputs.get("blocks"), "0")


class GpgKeyAlgorithms(unittest.TestCase):
    def test_thread_key_listing_blocks(self):
        # The exact key from the thread: ed25519 primary + cv25519 encryption subkey.
        s = scan({"keys.txt": "pub   ed25519 2026-11-04 [SC]\nsub   cv25519 2026-11-04 [E]\n"})
        self.assertEqual(s.rc, 1)
        self.assertEqual(s.outputs.get("blocks"), "2")
        self.assertIn("PQC-003", s.rules)

    def test_gpg_quick_gen_key_ed25519_blocks(self):
        s = scan({"gen.sh": "gpg --quick-gen-key 'a <a@b.c>' ed25519 sign 5y\n"})
        self.assertEqual(s.rc, 1)
        self.assertIn("PQC-003", s.rules)

    def test_p256_curve_name_blocks(self):
        s = scan({"gen.sh": "gpg --quick-gen-key 'a <a@b.c>' nistp256\n"})
        self.assertEqual(s.rc, 1)
        self.assertIn("PQC-008", s.rules)

    def test_p521_is_accepted_interim_warn(self):
        # Recommended path from the thread: P-521 passes with a warning, never blocks.
        s = scan({"gen.sh": "gpg --quick-gen-key 'a <a@b.c>' nistp521\n"})
        self.assertEqual(s.rc, 0)
        self.assertEqual(s.outputs.get("blocks"), "0")
        self.assertIn("PQC-006", s.rules)

    def test_rsa2048_gpg_blocks(self):
        s = scan({"gen.sh": "gpg --quick-gen-key 'a <a@b.c>' rsa2048\n"})
        self.assertEqual(s.rc, 1)
        self.assertIn("PQC-004", s.rules)


if __name__ == "__main__":
    unittest.main()
