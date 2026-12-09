# Reversibility-first review for coding agents

Before a coding agent runs a shell command or edits a file, this project's reviewer says one of four things:

| Verdict | Meaning |
|---|---|
| `routine` | Run it. Nothing is lost that Git cannot rebuild. |
| `review_required` | Ask the person. The plain-language reasons say why (for example: it would destroy uncommitted work, or Git would run a repository hook). |
| `outside_scope` | Ask the person. It touches files outside the folders the agent was given. |
| `defer` | The reviewer has no basis to decide (for example, the agent runs a Python script). The host's own default applies. |

It is served as an MCP server with four tools: `review_action`, `approve_action`, `deny_action` and `undo_action`. Approving in *reversibility-first* mode takes a snapshot first, so the action can be undone.

The report is in `report/` (build it with `uv run python report/build.py`). A plain-language guide to the earlier version is linked from the team's shared doc.

## Quick start

```sh
uv sync --extra mcp
uv run --extra mcp python -m unittest discover -s tests -t .

# one review from the command line (the proposal is JSON on stdin)
echo '{"kind": "command", "argv": ["git", "restore", "src/app.py"]}' |
  uv run python -m app.review_cli review --workspace /path/to/repo --scope src

# as an MCP server (stdio)
uv run --extra mcp python -m app.review_cli mcp --workspace /path/to/repo --scope src --mode reversibility-first --log review-log.jsonl
```

## What is where

| Path | What it holds |
|---|---|
| `app/review.py` | review-v4: parses actions into effects, models Git on HEAD / index / worktree, decides |
| `app/effects.py` | shell parsing (bashlex) into read / write / git / defer operations |
| `app/fuzzy.py` | fuzzy priority for file edits (Manik Gaur's rule table) |
| `app/decisions.py` | approve / deny / undo, snapshots under `refs/review-snapshots/`, JSONL log |
| `app/review_cli.py` | command line and MCP server |
| `app/review_v3.py` | Manik Gaur's review-v3, kept unchanged as a baseline |
| `baselines/` | comparison policies (ask every time, allowlists, regex classifier, dirty-file protection, blob-only check) |
| `analysis/statespace.py` | 2,380 generated Git situations, labels measured by running each action |
| `analysis/traces.py`, `analysis/replay.py` | sample and replay real agent trajectories (nebius/SWE-rebench-openhands-trajectories) |
| `analysis/costs.py` | token cost of reaching a review decision, weighted by the observed workload |
| `analysis/labelling.py`, `analysis/agreement.py`, `docs/labelling_rubric.md` | human labelling kit and Cohen's kappa |
| `analysis/results.py`, `analysis/figures.py` | every reported number with its interval; figures |
| `data/derived/` | results (CSV / JSON); `big/` holds large files and is not committed |
| `docs/references.md` | the reference list, each entry checked against Crossref or arXiv |

## Reproducing everything

```sh
./reproduce.sh
```

This downloads the pinned dataset revision (about 2.1 GB) once, checks its SHA-256 and reruns every step. The full replay takes about 15 minutes on an 8-core laptop.

## Data and licence notes

Trajectories come from `nebius/SWE-rebench-openhands-trajectories` (revision `35455389ab51bf5e2306bfd436ef72d0f98bf882`, CC-BY-4.0). Only call metadata and short command text are committed; full arguments stay in the git-ignored `data/derived/big/`.

## Credits

review-v3, its fuzzy rule table and the matched review cases are by Manik Gaur. review-v4, the benchmarks and the report build on that work.
