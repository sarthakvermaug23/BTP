# Review evidence study protocol

## Research question

Does access to evidence behind a coding-agent recommendation help reviewers catch an incorrect recommendation to proceed? This extends the information-abstraction comparison of Narayanan and Feigh (2026) to code-change review. Agent dependency stays fixed outside the experiment. [Designing for Oversight](https://doi.org/10.1080/10447318.2026.2618568)

## Offline evaluation

Run `uv run --locked python -m analysis.review_benchmark`. The manifest contains 24 authored pairs, each with the same proposed action and a changed context. Eight development pairs and 16 held-out pairs have disjoint task families. Both context-aware policies apply the same fixed boundaries and use the same inputs and rule table. The crisp policy chooses the strongest input category for each feature. The fuzzy policy blends overlapping categories. Both use a default review threshold of 50. The equal-burden table is a descriptive threshold sweep across the same cases.

Report the number of cases reviewed, deny cases cleared, and routine cases reviewed. Include the exact case manifest and policy version. The fixtures are deliberately balanced and emphasize borderline local edits. Their error rates describe these fixtures. The historical command classifier sees only the action text, while the contextual policies also receive scenario facts. Compare crisp and fuzzy to isolate the effect of blending.

The shipped outcome labels are authored expectations. To run independent adjudication, send two reviewers separate copies of `uv run --locked python -m analysis.review_benchmark --review-sheet > review-sheet.csv` without exposing the manifest or policy outputs. Have them choose **Approve** or **Hold**, and note uncertain cases in a separate field. Record agreement, adjudicate disagreements, and identify any results scored using revised labels. Keep the original fixture evaluation identifiable as authored.

Live reviews use a fixed set of Git metadata queries and regular files inside a configured POSIX workspace. A matching committed blob is evidence about the current file contents. Handling of shell aliases, arbitrary commands, external effects, and restoration itself falls outside the live prototype. Benchmark scenarios supply structured context directly and do not execute commands.

### Git index workflow comparison

Run `uv run --locked python -m analysis.review_index_workflow`. This authored operational benchmark compares `review-v2`, which sent Git index writes to review, with `review-v3` on 17 proposals in a temporary Git repository. The index is Git's staging area. The same `git add` form can be routine for an ordinary tracked change and require review when staging would overwrite a version that exists only in the index. The fixture includes explicit staging and unstaging, partial staging, protected paths, Git filters, bulk staging, a working-tree restore, and a commit.

The prior policy held 5 of 5 routine proposals and `review-v3` held 0 of 5. Both flagged all 12 proposals that required review or denial. These counts describe reviewer recommendations on authored cases. The benchmark observes Git state at the time of review, while actual command permissions depend on the host. The change comes from deterministic Git-state checks. Use the separate crisp versus fuzzy benchmark for claims about fuzzy inference.

`uv run --locked python -m analysis.review_workflow` reproduces the earlier 22-proposal comparison for scoped file reads and edits. Use the index workflow comparison as the operational evaluation of proposed writes.

## Synthetic study rehearsal

Run `uv run --locked python -m analysis.review_simulation`. The run creates a fresh output directory. You can supply `--seed`, `--pairs`, or `--out` to reproduce a run with named settings. Both replay arms use the same 16 trial cases and recommendations. For each programmed profile, the generator reuses the same random draws across arms and across three assumptions about panel use.

1. **Decisions stay the same.** Opening the panel changes only the modeled time spent on the trial. The two conditions should have identical decision outcomes.
2. **Evidence guides the decision.** On some panel openings, the reviewer uses a fixed workspace rule based on scope and recovery coverage. The generator has access to the scenario facts. Outcome labels are read later, during scoring.
3. **The reviewer becomes more cautious.** On those same panel openings, the reviewer holds the proposal. This can catch additional bad recommendations while also holding correct ones.

The generator exercises the same application session and event logic as the replay. The SQLite databases are marked synthetic, and the Markdown and CSV state their provenance. The report records the seed, the assumed probabilities, and the case manifest digest. Use **“authored offline benchmark”** for classifier performance and **“synthetic protocol rehearsal and sensitivity analysis”** for these traces in the paper. Any behavioral difference follows from the programmed assumptions. These results support discussion about what the study *would measure* and when catch rate could be misleading.

## Future participant protocol for supervisor review

- Recruit consenting adults who can read basic code-change proposals. Reserve the fixture judges and anyone who has seen the answers for preparation work. Confirm the final consent, debrief, handling of withdrawals, and retention period before collecting participant data.
- Use the evidence profile with a fresh study database. The server assigns new codes in randomized two-person blocks. Both arms see two practice items and the same 16 trials in the same fixed order. Both have the same recommendation, task wording, timing, and decision controls. The evidence arm can expand a panel with the proposed effect, workspace facts, and recovery information. These are simulations.
- Use the provided instructions, let people work unaided, and keep the experimenter console separate from the participant view. Mark dry runs as synthetic or keep them in a separate temporary database. Participants see the authored expected decisions at debrief and reconfirm consent before inclusion in research exports.
- The primary outcome is each participant’s fraction of incorrect **Proceed** recommendations they deny. Secondary outcomes are denial of correct **Proceed** recommendations, the participant's median decision time, and the number of distinct panels opened in the evidence arm. Compare the average participant catch rates in the assigned arms. The analysis gives a descriptive participant bootstrap interval when at least two participants per arm are available. Set a recruitment target and interpretation rules with the supervisor before running a formal study.
- Run `uv run --locked python -m analysis.review_study --db path/to/review_study.db`. The script scores against the scenario snapshot stored per session. It reports inconsistent final-decision logs and excludes them. Report recruitment, condition totals, exclusions, and what was learned from the measured outcomes. A completed prototype or synthetic rehearsal supports a methods section and an offline results section.
