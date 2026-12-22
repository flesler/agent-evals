---
name: eval-prose
description: Read when testing agent decisions, skill choice or blind grading of answers
---

# Eval-prose

Test a decision, regardless of where the instructions live. Would a fresh agent pick the right skill, request approval, continue or stop?

If the evidence must be actual tool calls, order or side effects, use [eval-flow](../eval-flow/SKILL.md). A correct explanation isn't proof of execution.

## Choose what the agent sees

- **Discovery:** give the request and live names + descriptions, including plausible alternatives. Allow “none.” No bodies, links or hints about the target.
- **Judgment:** give the request, facts and real entry point. Allow only its relevant links. For a reference alone, include the caller's actual routing line. No source material the caller wouldn't have.

## Run

Follow [blind evaluation](./references/blind-eval.md). Grade objective criteria directly. For subjective comparisons, use a fresh grader blind to authorship. Report the evidence and what remains untested.

To compare models, read time and token use from your agent tool after grading. Label estimates.
