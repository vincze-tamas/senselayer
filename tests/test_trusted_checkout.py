"""Workflow trust-boundary regression checks; no network or repository execution."""

import os
from pathlib import Path
import subprocess
import unittest


WORKFLOW = Path(__file__).parents[1] / ".github/workflows/codex-merge.yml"


class TrustedCheckoutTests(unittest.TestCase):
    def guard(self):
        text = WORKFLOW.read_text()
        section = text.split("      - name: Verify trusted checkout before execution\n", 1)[1]
        block = section.split("        run: |\n", 1)[1].split("      - name:", 1)[0]
        return "\n".join(line[10:] for line in block.splitlines())

    def test_literal_repository_and_ref_precede_guard_and_execution(self):
        text = WORKFLOW.read_text()
        self.assertIn("          repository: vincze-tamas/senselayer\n          ref: refs/heads/master\n", text)
        self.assertNotIn("ref: ${{ steps.trusted.outputs.sha }}", text)
        self.assertLess(text.index("name: Checkout trusted master only"), text.index("name: Verify trusted checkout"))
        self.assertLess(text.index("name: Verify trusted checkout"), text.index("name: Evaluate and reconcile"))
        self.assertIn("persist-credentials: false", text)

    def test_guard_accepts_only_the_resolved_commit(self):
        for actual, expected, success in (("a" * 40, "a" * 40, True),
                                          ("b" * 40, "a" * 40, False),
                                          ("a" * 40, "", False)):
            with self.subTest(actual=actual, expected=expected):
                script = 'git() { printf "%s\\n" "$ACTUAL_SHA"; };\n' + self.guard()
                result = subprocess.run(["bash", "-e", "-c", script], capture_output=True,
                                        env={**os.environ, "ACTUAL_SHA": actual,
                                             "TRUSTED_BASE_SHA": expected})
                self.assertEqual(result.returncode == 0, success)
