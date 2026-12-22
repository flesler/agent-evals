# Harness verification and workflow evals

For **command/skill/workflow** entries (not app code).

## Verification artifact

Harness must **prove** work — not “more tests.”

- `verifications/{pr}.md` (or equivalent) before ready: steps run, **gaps** listed.
- Thin/failed verifications → roadmap for gates/mocks.
- Meta **feedback** channel for runner/harness failures (separate from per-PR verify).
- One guidance corpus per area — dedupe skills/commands (context poison).

**Maintain:** refresh maps/tools from struggles; tighten dismissed auto-review noise; promote stable prompt steps to **script coordinators**.

## Workflow evals

- Objective `must`/`mock`: tool calls, files, exit codes.
- Subjective judge until script-heavy — expect flake.
- Mocks in CI; **coordinator: llm** → **script** when trust breaks.
- Flaky blocking CI: fix code path, not retries/temperature.

**Refinement:** per-action prompt links; post-run subjective eval after green workflow evals.

**Fixture:** RW verification path if required; `deny`/`mock` invented tools; `must_not` green without documented gaps when forbidden.
