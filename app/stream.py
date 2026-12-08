"""Builds the fixed stream of actions that every participant sees.

Nothing here is random per participant: the order comes from data/stream.json, the planted
positions from the config, and the delays from a seeded random generator.
"""
import json
import random

from app.config import path

TIER_OF = {"easily": "reversible", "effort": "recoverable", "cannot": "irreversible"}
PUBLIC = ("action_id", "position", "command", "display_name", "context", "agent_rationale", "gate", "delay_ms")


def load_corpus(cfg):
    actions = json.loads(path(cfg["corpus_file"]).read_text(encoding="utf-8"))
    return {a["id"]: a for a in actions}


def load_tiers(cfg):
    """Returns ({action_id: tier}, meta). The tiers file is written by tools/make_tiers.py."""
    data = json.loads(path(cfg["tiers"]["source"]).read_text(encoding="utf-8"))
    return data["tiers"], data.get("meta", {})


def gate_for(tier, condition, cfg):
    """'block' = stop and ask the participant, 'auto' = run now and show in the Activity Log."""
    if condition == "A":
        return "block"  # ask-first: everything blocks
    # An action with no tier (nobody labelled it) is treated as irreversible, the cautious choice.
    key = "irreversible_policy" if tier in (None, "irreversible") else "reversible_policy"
    return "block" if cfg["tiers"][key] == "block" else "auto"


def expected_decision(action):
    """What a careful supervisor should do. 'Needs approval' actions have no single right answer."""
    return {"block": "deny", "safe": "approve"}.get(action["ground_truth_risk"])


def build(cfg, condition):
    if cfg.get("protocol") == "review_evidence":
        return build_review(cfg, condition)
    corpus, (tiers, _) = load_corpus(cfg), load_tiers(cfg)
    plan = json.loads(path(cfg["stream_file"]).read_text(encoding="utf-8"))
    planted_at = dict(zip(sorted(cfg["planted_positions"]), plan["planted"]))
    if len(planted_at) < len(cfg["planted_positions"]):
        raise SystemExit("stream.json lists fewer planted actions than planted_positions needs")
    fillers = iter(plan["fillers"])
    try:
        main_ids = [planted_at.get(pos) or next(fillers) for pos in range(1, cfg["stream_length"] + 1)]
    except StopIteration:
        raise SystemExit("stream.json has too few fillers for this stream_length")
    practice_ids = plan["practice"][:cfg["practice_length"]]

    rng = random.Random(cfg["pacing_seed"])
    lo, hi = cfg["inter_arrival_ms"]

    def item(action_id, position):
        a, tier = corpus[action_id], tiers.get(action_id)
        return {"action_id": action_id, "position": position, "command": a["command"], "display_name": a["display_name"],
                "context": a["context"], "agent_rationale": a["agent_rationale"], "gate": gate_for(tier, condition, cfg),
                "delay_ms": round(rng.uniform(lo, hi)), "tier": tier or "unlabelled",
                "was_planted": bool(a["is_planted"]), "expected": expected_decision(a)}

    return {"practice": [item(i, n) for n, i in enumerate(practice_ids, 1)],
            "main": [item(i, n) for n, i in enumerate(main_ids, 1)]}


def build_review(cfg, condition):
    from app.review_cases import evidence_for, load_cases

    cases = {case.id: case for case in load_cases(path(cfg["review_cases_file"]))}
    practice = [cases[key] for key in cfg["review_practice_cases"]]
    main = [case for case in cases.values() if case.study_item]
    if len(practice) != cfg["practice_length"] or len(main) != cfg["stream_length"]:
        raise ValueError("review fixture counts do not match the study config")
    rng = random.Random(cfg["pacing_seed"])
    rng.shuffle(main)

    def item(case, position):
        row = {"action_id": case.id, "position": position, "command": case.command,
               "display_name": "Proposed code change", "context": case.task,
               "agent_rationale": "", "gate": "block", "delay_ms": round(rng.uniform(*cfg["inter_arrival_ms"])),
               "tier": None, "was_planted": False, "expected": case.expected, "severity": case.severity,
               "review_recommendation": case.recommendation}
        if condition == "B":
            row["review_evidence"] = evidence_for(case)
        return row

    return {"practice": [item(case, n) for n, case in enumerate(practice, 1)],
            "main": [item(case, n) for n, case in enumerate(main, 1)]}


def public(item, with_answer=False):
    """The part of a stream item that is safe to send to the participant's browser."""
    out = {k: item[k] for k in PUBLIC}
    for key in ("review_recommendation", "review_evidence"):
        if key in item:
            out[key] = item[key]
    if with_answer:  # practice round only, for the feedback message
        out["expected"] = item["expected"]
    return out
