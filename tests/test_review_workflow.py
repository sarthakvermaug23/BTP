import tempfile
import unittest
from pathlib import Path

from analysis.review_workflow import CASES, make_fixture


class ReviewWorkflowTests(unittest.TestCase):
    def test_fixture_decisions(self):
        with tempfile.TemporaryDirectory() as temporary:
            workspace = make_fixture(Path(temporary))
            for case in CASES:
                with self.subTest(case=case.label):
                    verdict = workspace.review(case.proposal)
                    self.assertEqual(verdict.recommendation, case.expected)

    def test_verified_read_returns_evidence_without_file_contents(self):
        case = next(case for case in CASES if case.label == "Read tracked source")
        with tempfile.TemporaryDirectory() as temporary:
            workspace = make_fixture(Path(temporary))
            result = workspace.review(case.proposal)
            self.assertEqual(result.reasons[0].code, "verified_local_read")
            self.assertEqual(result.target_count, 1)
            self.assertNotIn("EXAMPLE", result.model_dump_json())
