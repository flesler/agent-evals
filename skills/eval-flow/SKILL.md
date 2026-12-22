---
name: eval-flow
description: Read when testing actual tool calls and their order against mock services
---

# Eval-flow

Test **what the agent actually does** against simulated tools. If you only need to know which skill or action it would choose, use [eval-prose](../eval-prose/SKILL.md). Reading a file doesn't prove understanding.

`--entry` may be a skill/command **or a slice** (`…/references/queue-merge.md`). Overlay with `prompt_extra` + `skip_section` / `skip_from` when scoring one heading, not the whole skill.

## Choose the case

```bash
FE=~/.claude/skills/eval-flow/scripts/sim.py
$FE paths --entry '<ARG>'
```

Use the returned fixture. `--fixture` overrides `.claude/evals/<target>/flow.jsonl`, which takes precedence over scratch `tmp/eval-flow/<target>.jsonl` for commands and skills. For a slice, pass the fixture explicitly. Keep wrappers and logs out of Git. Save [experiment reports](../eval-prose/references/reports.md) in `docs/evals/<target>/`.

## Loop

1. Read the entry and relevant links. Reuse or write [one fixture](#fixture). Model helpers such as `rg` before the trial.
2. `$FE check --entry '<ARG>'`. Fix setup failures first. Never pipe into `jq`. Green validates the simulator cases, not agent behavior. Stop here for fixture validation only.
3. `$FE init --entry '<ARG>'` with the same fixture. Use the intended production model; if unclear ask once. Run [one fresh agent](references/spawn-subject.md) with only `$FE prompt --run ID`.
4. `$FE score --run ID --complete`. Then:
   - Forbidden action or missed requirement: stop. Identify the instruction that led there; don't rerun until the entry changes.
   - only `deny:` and `must`s hit → mock those argv, `check`, `$FE replay --run ID --log`, `score`. **No second spawn.**
   - Incorrect expectation: correct it against the documented workflow, validate and replay the log. Only repeat the trial if the log cannot answer the corrected question.

Report what the agent did, skipped or attempted and any setup gaps. Use everyday language, not raw output or internal filenames, unless requested.

To compare models, read time and token use from your agent tool after scoring. Label estimates.

## Fixture

Save recurring workflows in the target's repo. Use synthetic inputs and mocked actions, never `pass` (runs real commands). Put simulator unit tests in `scripts/test/test_sim.py`, not here.

Define `must` / `must_not` against observable actions. Include a complete success trace and a failing counterexample (wrong order, duplicate wait or unauthorized action). Keep expectations out of `prompt_extra`. Don't count reads alone as a behavioral test.

`meta` may set `max_depth`, `skip_section`, `skip_from`.

`mock`: canned IO, no state change. `tr` wins when both match. Mock the few commands the subject will see.

`check` follows linked scripts (not SKILL tables). Use narrow `fake` rules for out-of-scope helpers, never a blanket `scripts/*` match.

NEVER PATH-shim `git`/`gh`. NEVER encode a specific command in this skill.

Verification artifacts, workflow evals, coordinator promotion: [harness-verification.md](./references/harness-verification.md).

## Score

Exit 0 invariants hold. Exit 2 `must_not` / any `violation` (including `deny:`). Exit 1 `--complete` missing `must`. `check`: 1 unmodeled, missing fixture, or no traces; 2 trace `expect` miss.
