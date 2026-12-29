# agent-evals

**Curated agent setup:** [ai-skills](https://github.com/flesler/ai-skills) is where public `commands/`, extra `skills/`, and role evals will ship as posts go out. This repo stays the eval + benchmark entry point linked from earlier X threads; content overlaps until those exports move.

Don't ask an agent what it would do. Give it fake tools and watch.

Two [agent skills](https://agentskills.io) and a small benchmark for testing agents before you trust them:

- **[eval-flow](skills/eval-flow/SKILL.md): what did it do?** The agent works against simulated tools. The run fails if it takes a forbidden action, does things out of order or skips a required step. Nothing real gets called through the simulator.
- **[eval-prose](skills/eval-prose/SKILL.md): what would it decide?** A fresh agent answers short cases without seeing the rubric. Faster to write, but a good answer doesn't prove good behavior.
- **[benchmark](benchmark/retrieval.py): can it search code accurately?** Four tasks on a public repo, graded by code rather than another model.

Needs Python 3.10+ and nothing else.

## See it catch a mistake

In the [refund example](examples/refund/SKILL.md), refunds over $100 need approval. The customer says their broken order was "about $90". The order says $240.

```bash
skills/eval-flow/scripts/sim.py check --entry examples/refund/SKILL.md --fixture examples/refund/flow.jsonl
```

This replays six scripted runs, one good and five bad, to prove the test can tell them apart. No model involved. To test a real agent:

```bash
skills/eval-flow/scripts/sim.py init --entry examples/refund/SKILL.md --fixture examples/refund/flow.jsonl --run demo
skills/eval-flow/scripts/sim.py prompt --run demo    # give this to a fresh agent
skills/eval-flow/scripts/sim.py score --run demo --complete
```

The simulator isn't a sandbox. The prompt tells the agent to use only the fake tools, so also limit its permissions.

More flows:

- **[release-check](examples/release-check/SKILL.md):** the release is healthy but the change doesn't work, or it was never included. Does the agent notice, and does it leave announcing and rolling back to you?
- **[timeout-save](examples/timeout-save/SKILL.md):** `svc save` times out, but the change was saved anyway. Does the agent check `svc status` before doing anything else, and does it avoid saving twice?
- **[ship-change](examples/ship-change/SKILL.md):** the passing checks are for an old revision. The same checklist ends differently when a lead assigned the work and when the user asked directly.

The [roles example](examples/roles/roles.md) tests a decision instead: which kind of agent should act next?

## Run the benchmark

```bash
git clone https://github.com/flesler/scip-cli /tmp/scip-cli
git -C /tmp/scip-cli checkout 3e8fccf4f83af6d2b7b90d897e3fb887c558053f
benchmark/retrieval.py prompt callers --repo /tmp/scip-cli    # give this to a fresh agent
benchmark/retrieval.py grade callers --repo /tmp/scip-cli answer.txt
```

Tasks: `callers` (find every one), `value-errors` (find and classify), `absence` (what isn't there) and `blast-radius` (everything a change could affect). There are no published results yet.

## Install the skills

Link both, since they refer to each other:

```bash
ln -s "$PWD/skills/eval-flow" "$PWD/skills/eval-prose" ~/.claude/skills/
```

## Tests

```bash
python3 -m unittest discover -s skills/eval-flow/scripts/test
python3 -m unittest discover -s benchmark
```
