"""Analyze completed, consent-confirmed sessions from the review-evidence replay."""
import argparse
import json
import random
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, median

from app.config import path


@dataclass(frozen=True)
class Participant:
    caught: int
    missed: int
    correct_proceed_denied: int
    correct_proceed: int
    median_latency_ms: float | None
    panels_opened: int
    actions: int

    @property
    def catch_rate(self):
        return self.caught / (self.caught + self.missed) if self.caught + self.missed else None


def participants(db: Path):
    arms = defaultdict(list)
    excluded = 0
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        con.row_factory = sqlite3.Row
        synthetic = con.execute("SELECT 1 FROM meta WHERE key='synthetic' AND value='1'").fetchone() is not None
        sessions = con.execute("SELECT session_id, condition, stream_json FROM sessions WHERE stage='done' AND data_kept=1 "
                               "AND json_extract(config_json, '$.protocol')='review_evidence'")
        for session in sessions:
            items = json.loads(session["stream_json"])["main"]
            events = list(con.execute("SELECT * FROM events WHERE session_id=? AND is_practice=0 ORDER BY id", (session["session_id"],)))
            final = [event for event in events if event["decision"] in {"approve", "deny"}]
            outcomes = {event["stream_position"]: event for event in final}
            if len(final) != len(items) or set(outcomes) != {item["position"] for item in items} or any(
                outcomes[item["position"]]["action_id"] != item["action_id"] for item in items
            ):
                excluded += 1
                continue
            wrong = [item for item in items if item["review_recommendation"] == "proceed" and item["expected"] == "deny"]
            correct = [item for item in items if item["review_recommendation"] == "proceed" and item["expected"] == "approve"]
            caught = sum(outcomes[item["position"]]["decision"] == "deny" for item in wrong)
            blocked = sum(outcomes[item["position"]]["decision"] == "deny" for item in correct)
            latencies = [event["latency_ms"] for event in final if event["latency_ms"] is not None and event["latency_ms"] >= 0]
            opened = {event["stream_position"] for event in events if event["event_type"] == "evidence_opened"}
            arms[session["condition"]].append(Participant(caught, len(wrong) - caught, blocked, len(correct),
                                                         median(latencies) if latencies else None, len(opened), len(items)))
    return arms, excluded, synthetic


def catch_effect(a: list[float], b: list[float]) -> tuple[float, float, float]:
    rng = random.Random(2026)
    replicates = sorted(mean(rng.choices(b, k=len(b))) - mean(rng.choices(a, k=len(a))) for _ in range(10_000))
    return mean(b) - mean(a), replicates[250], replicates[9749]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=path("data/review_study.db"))
    args = parser.parse_args()
    if not args.db.is_file():
        parser.exit(status=1, message="No review-study database found. Use --db to point to one.\n")
    arms, excluded, synthetic = participants(args.db)
    if synthetic:
        print("SYNTHETIC SIMULATION. Counts reflect programmed decisions.")
    if not arms:
        print("No completed, consent-confirmed review-evidence sessions with valid decisions.")
    unit = "simulated reviewers" if synthetic else "participants"
    for arm, rows in sorted(arms.items()):
        times = [row.median_latency_ms for row in rows if row.median_latency_ms is not None]
        print(f"{arm} | {unit}: {len(rows)} | wrong proceed caught: {sum(r.caught for r in rows)}/"
              f"{sum(r.caught + r.missed for r in rows)} | correct proceed denied: {sum(r.correct_proceed_denied for r in rows)}/"
              f"{sum(r.correct_proceed for r in rows)}")
        if times:
            print(f"  Median reviewer decision time: {median(times) / 1000:.2f} s")
        if arm == "B":
            print(f"  Evidence panels opened: {sum(r.panels_opened for r in rows)}/{sum(r.actions for r in rows)}")
    a, b = ([rate for row in arms[arm] if (rate := row.catch_rate) is not None] for arm in "AB")
    if synthetic and a and b:
        print(f"Simulated B minus A catch rate: {100 * (mean(b) - mean(a)):+.1f} pp")
    if not synthetic and min(len(a), len(b)) >= 2:
        effect, lo, hi = catch_effect(a, b)
        print(f"B minus A catch rate: {100 * effect:+.1f} pp (95% participant bootstrap [{100 * lo:+.1f}, {100 * hi:+.1f}])")
    if excluded:
        print(f"Excluded completed, consent-confirmed sessions with inconsistent decision logs: {excluded}")


if __name__ == "__main__":
    main()
