import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from analysis.review_study import participants
from app import config, stream, study_core
from app.db import Store
from app.server import create_app


class ReplayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        database = Path(temp.name) / "study.db"
        self.cfg = config.load("config/review_study.yaml", str(database))
        self.cfg["condition"] = "B"
        self.client = self.enterContext(TestClient(create_app(self.cfg)))
        self.store = Store(database)
        self.addCleanup(self.store.close)

    def post(self, endpoint, **body):
        response = self.client.post(f"/api/study/{endpoint}", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_only_evidence_varies_between_conditions(self):
        summary = stream.build(self.cfg, "A")["main"]
        evidence = stream.build(self.cfg, "B")["main"]
        self.assertEqual(len(summary), 16)
        self.assertTrue(all(row["gate"] == "block" for row in evidence))
        self.assertTrue(any(row["expected"] == "deny" and row["review_recommendation"] == "hold" for row in evidence))
        self.assertTrue(any(row["expected"] == "deny" and row["review_recommendation"] == "proceed" for row in evidence))
        for first, second in zip(summary, evidence):
            self.assertFalse("review_evidence" in first)
            self.assertIn("review_evidence", second)
            self.assertEqual(first, {key: value for key, value in second.items() if key != "review_evidence"})
            self.assertNotIn("expected", stream.public(second))

    def test_evidence_retry_and_consent_filtered_export(self):
        started = self.post("start", code="DEMO-K")
        sid = started["session_id"]
        stage = lambda name: self.post("stage", session_id=sid, stage=name)
        event = lambda kind, **fields: self.post("event", session_id=sid, event_type=kind, **fields)
        self.assertNotIn("DEMO-K", self.client.get("/api/export/sessions.csv").text)
        stage("instructions")
        stage("practice")
        for action in started["practice"]:
            event("approved", is_practice=True, position=action["position"])
        stage("main")
        event("evidence_opened", position=1)
        self.assertTrue(event("evidence_opened", position=1)["duplicate"])
        event("denied", position=1, latency_ms=100)
        self.assertTrue(event("denied", position=1, latency_ms=100)["duplicate"])
        for action in started["main"][1:]:
            event("approved", position=action["position"], latency_ms=100)
        stage("questionnaire")
        answers = {item["id"]: 3 for item in started["settings"]["questionnaire"]["items"]}
        self.post("questionnaire", session_id=sid, answers=answers)
        self.assertIn("review_results", self.client.get(f"/api/study/debrief/{sid}").json())
        self.post("finish", session_id=sid, keep_data=True)
        self.assertIn("DEMO-K", self.client.get("/api/export/sessions.csv").text)
        self.assertEqual(self.store.one("SELECT COUNT(*) n FROM events WHERE event_type='evidence_opened'")["n"], 1)
        self.assertEqual(self.store.one("SELECT COUNT(*) n FROM events WHERE event_type='denied'")["n"], 1)
        arms, excluded, synthetic = participants(self.store.path)
        self.assertEqual((len(arms["B"]), excluded, synthetic), (1, 0, False))
        self.assertEqual((arms["B"][0].actions, arms["B"][0].panels_opened), (16, 1))

    def test_withdrawal_is_excluded_from_research_exports(self):
        started = self.post("start", code="DEMO-WITHDRAWN")
        sid = started["session_id"]
        self.store.write("UPDATE sessions SET stage='debrief' WHERE session_id=?", (sid,))
        self.post("finish", session_id=sid, keep_data=False)
        self.assertNotIn("DEMO-WITHDRAWN", self.client.get("/api/export/sessions.csv").text)
        self.assertNotIn("DEMO-WITHDRAWN", self.client.get("/api/export/events.csv").text)

    def test_randomized_assignments_balance_consecutive_pairs(self):
        self.cfg["condition"] = "randomized"
        for n in range(3):
            first = study_core.start_or_resume(self.store, self.cfg, f"ATTEMPT-{n}-1")
            second = study_core.start_or_resume(self.store, self.cfg, f"ATTEMPT-{n}-2")
            self.assertEqual({first["condition"], second["condition"]}, {"A", "B"})
            self.assertEqual(study_core.start_or_resume(self.store, self.cfg, f"ATTEMPT-{n}-1")["session_id"],
                             first["session_id"])

    def test_aborted_progress_write_rolls_back_decision(self):
        session = study_core.start_or_resume(self.store, self.cfg, "RETRY")
        study_core.advance(self.store, session, "instructions")
        study_core.advance(self.store, session, "practice")
        with self.store.lock:
            self.store.con.execute("CREATE TRIGGER reject_progress BEFORE UPDATE OF practice_pos ON sessions "
                                   "BEGIN SELECT RAISE(ABORT, 'test interruption'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            study_core.record(self.store, session, "approved", True, 1)
        with self.store.lock:
            self.store.con.execute("DROP TRIGGER reject_progress")
        study_core.record(self.store, session, "approved", True, 1)
        self.assertEqual(self.store.one("SELECT COUNT(*) n FROM events WHERE decision='approve'")["n"], 1)
        original = json.loads(self.store.one("SELECT stream_json FROM sessions")["stream_json"])
        self.assertIn("expected", original["practice"][0])
