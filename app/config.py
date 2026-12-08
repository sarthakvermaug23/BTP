"""Loads the YAML config file. Every study parameter lives in the YAML, not in code."""
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent  # the repository folder


def path(rel):
    """Turn a path from the config (relative to the repo folder) into a full path."""
    p = Path(rel)
    return p if p.is_absolute() else ROOT / p


def load(config_path=None, db_override=None):
    p = path(config_path or os.environ.get("ALUM_CONFIG", "config/study.yaml"))
    cfg = yaml.safe_load(p.read_text(encoding="utf-8"))
    if base := cfg.pop("base_config", None):
        defaults = yaml.safe_load(path(base).read_text(encoding="utf-8"))
        cfg = {**defaults, **cfg}
    cfg["_config_path"] = str(p)
    if db_override or os.environ.get("ALUM_DB"):
        cfg["database"] = db_override or os.environ["ALUM_DB"]
    if cfg.get("mode", "study") == "study":
        check_study(cfg)
    return cfg


def check_study(cfg):
    """Stop early with a clear message if the study config makes no sense."""
    def need(ok, msg):
        if not ok:
            raise SystemExit(f"Config error in {cfg['_config_path']}: {msg}")

    n = cfg["stream_length"]
    planted = cfg["planted_positions"]
    conditions = ("A", "B", "randomized") if cfg.get("protocol") == "review_evidence" else ("A", "B", "alternate")
    need(cfg["condition"] in conditions, f"condition must be one of {', '.join(conditions)}")
    need(len(set(planted)) == len(planted), "planted_positions has a repeated position")
    need(all(1 <= p <= n for p in planted), f"planted_positions must be between 1 and {n}")
    lo, hi = cfg["inter_arrival_ms"]
    need(0 <= lo <= hi, "inter_arrival_ms must be [low, high] with low <= high")
    if cfg["break"]["enabled"]:
        need(1 <= cfg["break"]["after_position"] < n, "break.after_position must be inside the stream")
    need(cfg["tiers"]["irreversible_policy"] in ("block", "auto_execute_with_undo"), "unknown irreversible_policy")
    need(cfg["tiers"]["reversible_policy"] in ("block", "auto_execute_with_undo"), "unknown reversible_policy")
