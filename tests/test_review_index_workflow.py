import tempfile
import unittest
from pathlib import Path

from analysis.review_index_workflow import CASES, make_index_fixture
from analysis.review_workflow import fixture_git
from app.review import Proposal


class ReviewIndexWorkflowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.workspace = make_index_fixture(self.root)

    def test_fixture_decisions_preserve_the_index(self):
        index_before = fixture_git(self.root, "ls-files", "--stage")
        for case in CASES:
            with self.subTest(case=case.label):
                self.assertEqual(self.workspace.review(case.proposal).recommendation, case.expected)
        self.assertEqual(fixture_git(self.root, "ls-files", "--stage"), index_before)

    def test_stage_and_unstage_change_only_index(self):
        path = "src/working.txt"
        before = (self.root / path).read_bytes()
        committed = fixture_git(self.root, "show", f"HEAD:{path}")
        for argv, reason, expected_index in (
            (["git", "add", "--", path], "verified_stage", before),
            (["git", "restore", "--staged", "--", path], "verified_unstage", committed),
        ):
            result = self.workspace.review(Proposal(kind="command", argv=argv))
            self.assertEqual(result.recommendation, "routine")
            self.assertEqual(result.reasons[0].code, reason)
            fixture_git(self.root, *argv[1:])
            self.assertEqual(fixture_git(self.root, "show", f":{path}"), expected_index)
            self.assertEqual((self.root / path).read_bytes(), before)

    def test_same_stage_command_holds_when_index_has_distinct_work(self):
        path = "src/working.txt"
        proposal = Proposal(kind="command", argv=["git", "add", "--", path])
        self.assertEqual(self.workspace.review(proposal).recommendation, "routine")
        fixture_git(self.root, "add", "--", path)
        (self.root / path).write_text("Another working version\n", encoding="utf-8")
        result = self.workspace.review(proposal)
        self.assertEqual(result.recommendation, "review_required")
        self.assertEqual(result.reasons[0].code, "index_only_changes")

    def test_configured_post_index_change_hook_requires_review(self):
        hooks = self.root / "hooks-demo"
        hooks.mkdir()
        hook = hooks / "post-index-change"
        hook.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        hook.chmod(0o755)
        fixture_git(self.root, "config", "core.hooksPath", str(hooks))
        proposal = Proposal(kind="command", argv=["git", "add", "--", "src/working.txt"])
        result = self.workspace.review(proposal)
        self.assertEqual(result.recommendation, "review_required")
        self.assertEqual(result.reasons[0].code, "index_hook")
