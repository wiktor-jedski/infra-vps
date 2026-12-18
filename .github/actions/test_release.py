import unittest
from contextlib import redirect_stdout
from io import StringIO

from release import PACKAGES, REGISTRY, release_mode, scan_report, validate_refs


class ReleaseChecks(unittest.TestCase):
    def test_only_master_can_publish(self):
        master = "refs/heads/master"
        self.assertIn("tests passed", release_mode("push", master))
        self.assertIn("tests bypassed", release_mode("workflow_dispatch", master))
        for ref in ("refs/tags/master", "refs/heads/experiment", "refs/pull/42/merge"):
            self.assertIsNone(release_mode("workflow_dispatch", ref))
            with self.assertRaises(SystemExit):
                release_mode("push", ref)
        for event in ("pull_request", "pull_request_target"):
            with self.assertRaises(SystemExit):
                release_mode(event, master)

    def test_secret_blocks_release_without_exposing_match(self):
        log = StringIO()
        report = {"Results": [{"Secrets": [{"Match": "private value", "Severity": "LOW"}]}]}
        with redirect_stdout(log):
            self.assertFalse(scan_report("homepage", report))
        self.assertNotIn("private value", log.getvalue())

    def test_report_unfixed_and_block_fixable_severe_findings(self):
        for severity in ("MEDIUM", "HIGH", "CRITICAL"):
            finding = {"Severity": severity, "VulnerabilityID": "CVE-test"}
            report = {"Results": [{"Vulnerabilities": [finding]}]}
            log = StringIO()
            with redirect_stdout(log):
                self.assertTrue(scan_report("homepage", report))
                finding["FixedVersion"] = "1.1"
                self.assertEqual(scan_report("homepage", report), severity == "MEDIUM")
            if severity != "MEDIUM":
                self.assertIn("CVE-test", log.getvalue())
                self.assertIn("unfixed", log.getvalue())

    def test_reject_partial_or_substituted_release(self):
        packages = PACKAGES["wiktor-jedski/changes"]
        frontend, backend = [REGISTRY + name + "@sha256:" + "a" * 64 for name in packages]
        for refs in ([frontend], [frontend, backend, backend], [frontend, frontend],
                     [frontend, backend[:-1]], [frontend, REGISTRY + "changes-backend:latest"]):
            with self.assertRaises((ValueError, SystemExit)):
                validate_refs(packages, refs)
