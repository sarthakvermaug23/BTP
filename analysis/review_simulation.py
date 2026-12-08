"""Run the authored benchmark and a synthetic rehearsal of the review-evidence study."""
import argparse
import csv
import hashlib
import random
import tempfile
from contextlib import redirect_stdout
from dataclasses import dataclass
from pathlib import Path

from analysis.review_benchmark import print_report
from analysis.review_study import Participant, participants
from app import config, study_core as core
from app.db import Store
from app.review import ReviewFacts
from app.review_cases import load_cases

MODELS = {
    "same_decisions": "Opening evidence never changes the simulated reviewer's decision.",
    "uses_evidence": "After opening a panel, a reviewer may act on a fixed workspace-evidence rule.",
    "holds_on_evidence": "After opening a panel, a reviewer may hold the proposal regardless of its evidence.",
}
FOLLOW_RATE = 0.80
OPEN_RATE = 0.55
ACT_RATE = 0.65
MIN_COVERAGE = 0.75


@dataclass(frozen=True)
class Draw:
    follow: float
    open_panel: float
    act: float
    latency_ms: int


def decide(recommendation: str, facts: ReviewFacts, arm: str, model: str, draw: Draw) -> tuple[bool, bool]:
    """Return approval and panel use. The decision sees no expected answer."""
    approve = (recommendation == "proceed") == (draw.follow < FOLLOW_RATE)
    opened = arm == "B" and draw.open_panel < OPEN_RATE
    if opened and draw.act < ACT_RATE:
        if model == "holds_on_evidence":
            approve = False
        elif model == "uses_evidence":
            approve = facts.boundary is None and facts.recoverable_count is not None and (
                facts.recoverable_count >= MIN_COVERAGE * facts.target_count)
    return approve, opened


def replay(store, cfg, facts_by_id, model, arm, index, draws):
    started = 1_800_000_000_000 + index * 60_000
    session = core.start_or_resume(store, {**cfg, "condition": arm}, f"SIM-{index:03d}-{arm}", started_at_ms=started)
    core.advance(store, session, "instructions")
    core.advance(store, session, "practice")
    clock = started
    for stage in ("practice", "main"):
        practice = stage == "practice"
        if not practice:
            core.advance(store, session, "main")
        for item, draw in zip(session["stream"][stage], draws[stage], strict=True):
            position = item["position"]
            approved, opened = decide(item["review_recommendation"], facts_by_id[item["action_id"]], arm, model, draw)
            clock += item["delay_ms"]
            core.record(store, session, "shown", practice, position, shown_at_ms=clock)
            if opened:
                core.record(store, session, "evidence_opened", practice, position, decided_at_ms=clock + 100)
            latency = draw.latency_ms + (450 if opened else 0)
            event = "approved" if approved else "denied"
            core.record(store, session, event, practice, position, shown_at_ms=clock,
                        decided_at_ms=clock + latency, latency_ms=latency)
            clock += latency
    core.advance(store, session, "questionnaire")
    core.save_questionnaire(store, session, {}, "", at_ms=clock)
    core.finish(store, session, True, at_ms=clock)


def simulate(cfg, cases, pairs: int, seed: int, model: str, db: Path):
    rng = random.Random(seed)
    facts_by_id = {case.id: case.facts for case in cases}
    cfg = {**cfg, "database": str(db)}
    store = Store(db)
    try:
        with store.transaction():
            store.write("INSERT INTO meta VALUES ('synthetic', '1')")
            store.write("INSERT INTO meta VALUES ('simulation_model', ?)", (model,))
            store.write("INSERT INTO meta VALUES ('simulation_seed', ?)", (str(seed),))
            lengths = {"practice": cfg["practice_length"], "main": cfg["stream_length"]}
            for index in range(1, pairs + 1):
                draws = {stage: [Draw(rng.random(), rng.random(), rng.random(), rng.randint(700, 3000))
                                 for _ in range(length)] for stage, length in lengths.items()}
                for arm in "AB":
                    replay(store, cfg, facts_by_id, model, arm, index, draws)
    finally:
        store.close()


def summarize(model: str, arm: str, rows: list[Participant]):
    caught = sum(row.caught for row in rows)
    wrong = caught + sum(row.missed for row in rows)
    correct = sum(row.correct_proceed for row in rows)
    return {"data_type": "synthetic", "model": model, "arm": arm, "simulated_reviewers": len(rows),
            "incorrect_proceeds_caught": caught, "incorrect_proceeds": wrong,
            "correct_proceeds_held": sum(row.correct_proceed_denied for row in rows), "correct_proceeds": correct,
            "evidence_opened": sum(row.panels_opened for row in rows), "reviewed_actions": sum(row.actions for row in rows)}


def write_summary(out: Path, rows: list[dict], seed: int, pairs: int, digest: str) -> None:
    with (out / "synthetic_summary.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    lines = ["# Synthetic study rehearsal", "", "**All reviewer decisions in this report are simulated.**", "",
             f"Seed `{seed}`. Each model runs {pairs} paired synthetic profiles through both conditions. "
             "Case order, recommendations, and the random draws for each profile are identical across conditions.", "",
             f"Case manifest SHA-256 `{digest}`.", "",
             f"All profiles follow the displayed recommendation with probability {FOLLOW_RATE:.0%} before considering evidence. "
             f"In condition B, a panel is opened with probability {OPEN_RATE:.0%}. The two reactive models act on an open panel "
             f"with probability {ACT_RATE:.0%}. The evidence rule holds boundary cases and cases with less than {MIN_COVERAGE:.0%} recovery coverage.", "",
             *(f"- **{key}**. {value}" for key, value in MODELS.items()), "",
             "| Model | Arm | Incorrect Proceed caught | Correct Proceed held | Evidence opened |",
             "|---|---|---:|---:|---:|"]
    for row in rows:
        lines.append(f"| {row['model']} | {row['arm']} | {row['incorrect_proceeds_caught']}/{row['incorrect_proceeds']} "
                     f"| {row['correct_proceeds_held']}/{row['correct_proceeds']} | {row['evidence_opened']}/{row['reviewed_actions']} |")
    lines += ["", "The neutral model checks that a display change alone leaves the simulated decisions identical. "
              "Differences in the reactive models follow from the programmed behavior assumptions. "
              "The separate offline benchmark scores classifier outputs against authored scenario judgments."]
    (out / "synthetic_study.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--pairs", type=int, default=24, help="number of simulated profiles per model and condition")
    parser.add_argument("--out", type=Path, help="new output directory, defaults to a fresh directory in outputs")
    args = parser.parse_args()
    if not 1 <= args.pairs <= 500:
        parser.error("--pairs must be between 1 and 500")
    if args.out:
        out = args.out.resolve()
        try:
            out.mkdir(parents=True)
        except FileExistsError:
            parser.error("--out must be a new directory")
    else:
        root = config.path("outputs")
        root.mkdir(exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="review-eval-", dir=root))
    cfg = config.load("config/review_study.yaml")
    case_file = config.path(cfg["review_cases_file"])
    cases = load_cases(case_file)
    digest = hashlib.sha256(case_file.read_bytes()).hexdigest()
    with (out / "offline_benchmark.txt").open("w", encoding="utf-8") as handle, redirect_stdout(handle):
        print_report([case for case in cases if case.split == "held_out"], "held_out")
    rows = []
    for model in MODELS:
        db = out / f"synthetic_{model}.db"
        simulate(cfg, cases, args.pairs, args.seed, model, db)
        arms, excluded, synthetic = participants(db)
        if not synthetic or excluded or any(len(arms[arm]) != args.pairs for arm in "AB"):
            raise RuntimeError(f"incomplete synthetic dataset for {model}")
        rows.extend(summarize(model, arm, arms[arm]) for arm in "AB")
    write_summary(out, rows, args.seed, args.pairs, digest)
    print(f"Authored benchmark and SYNTHETIC study rehearsal saved to {out}")


if __name__ == "__main__":
    main()
