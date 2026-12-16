#!/usr/bin/env python3
"""Tests for dependency-manifest scanning (PQC-D01 block, PQC-D02 warn)."""
import unittest

from helpers import scan


class BlockedDependencies(unittest.TestCase):
    CASES = {
        "package.json": '{\n  "dependencies": {\n    "tweetnacl": "^1.0.3"\n  }\n}\n',
        "web/package.json": '{"dependencies": {"@noble/ed25519": "^2.0.0"}}\n',
        "requirements.txt": "pynacl==1.5.0\n",
        "requirements-dev.in": "pycrypto>=2.6\n",
        "pyproject.toml": '[project]\ndependencies = ["ed25519>=1.5"]\n',
        "Cargo.toml": '[dependencies]\ned25519-dalek = "2"\n',
        "Gemfile": "gem 'rbnacl'\ngem 'libsodium'\n",
    }

    def test_each_manifest_blocks(self):
        for path, text in self.CASES.items():
            with self.subTest(path=path):
                s = scan({path: text})
                self.assertEqual(s.rc, 1, s.stdout + s.report)
                self.assertIn("PQC-D01", s.rules)


class WarnedDependencies(unittest.TestCase):
    CASES = {
        "package.json": '{"dependencies": {"jsonwebtoken": "^9.0.0"}}\n',
        "requirements.txt": "cryptography==42.0.0\npython-jose\n",
        "go.mod": "require golang.org/x/crypto v0.20.0\n",
        "pom.xml": "<artifactId>bcprov-jdk18on</artifactId>\n",
    }

    def test_each_manifest_warns_without_failing(self):
        for path, text in self.CASES.items():
            with self.subTest(path=path):
                s = scan({path: text})
                self.assertEqual(s.rc, 0, s.stdout + s.report)
                self.assertEqual(s.outputs.get("blocks"), "0")
                self.assertIn("PQC-D02", s.rules)


class NotManifests(unittest.TestCase):
    def test_non_manifest_file_not_flagged_by_dependency_rules(self):
        s = scan({"docs/notes.md": "we use tweetnacl and cryptography in the demo\n"})
        self.assertNotIn("PQC-D01", s.rules)
        self.assertNotIn("PQC-D02", s.rules)

    def test_lockfiles_stay_excluded(self):
        s = scan({"package-lock.json": '{"packages": {"node_modules/tweetnacl": {}}}\n'})
        self.assertEqual((s.rc, s.stdout, s.report), (0, "", ""))

    def test_actions_lockfile_is_excluded(self):
        # actions.lock records commits as "sha1-<hex>", which would otherwise trip the SHA-1 rule.
        s = scan({".github/workflows/actions.lock":
                  "dependencies:\n    'actions/checkout@v4.4.0':\n        commit: 'sha1-11d5960a326750d5838078e36cf38b85af677262'\n"})
        self.assertEqual((s.rc, s.stdout, s.report), (0, "", ""))

    def test_lookalike_package_names_do_not_match(self):
        s = scan({"requirements.txt": "mycryptography-tools==1\nmd5sum-helper==2\nsha1-utils-extra\n"})
        self.assertNotIn("PQC-D01", s.rules)
        self.assertNotIn("PQC-D02", s.rules)


class Carveouts(unittest.TestCase):
    def test_pqc_library_on_same_line_suppresses(self):
        s = scan({"requirements.txt": "cryptography  # with liboqs hybrid support\n"})
        self.assertEqual((s.rc, s.stdout, s.report), (0, "", ""))

    def test_exempt_in_package_json_via_comment_key(self):
        # JSON has no comments, so the marker goes in a "//" key on the line above.
        text = ('{\n  "dependencies": {\n'
                '    "//": "pqc-exempt: vendor SDK requires it SEC-9",\n'
                '    "tweetnacl": "^1.0.3"\n  }\n}\n')
        s = scan({"package.json": text})
        self.assertEqual(s.rc, 0, s.stdout + s.report)
        self.assertEqual(s.outputs.get("exempted"), "1")
        self.assertIn("SEC-9", s.report)

    def test_exempt_in_requirements_comment(self):
        s = scan({"requirements.txt": "# pqc-exempt: legacy signer SEC-9\npynacl==1.5.0\n"})
        self.assertEqual(s.rc, 0, s.stdout + s.report)
        self.assertEqual(s.outputs.get("exempted"), "1")


if __name__ == "__main__":
    unittest.main()
