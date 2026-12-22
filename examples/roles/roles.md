# Agent roles

Pick the role from what a mistake would cost, then the cheapest model that passes your eval for that role.

- **Planner:** decides what to build and what counts as done. Mistakes here spread to everything after it, so use the strongest model.
- **Orchestrator:** hands out work, checks results against the goal and sends back what falls short. Needs judgment more than coding skill.
- **Executor:** delivers one well-defined change with its tests. Raises contradictions in the spec instead of settling them.
- **Scout:** finds things and reports where they are. Use a cheap model when someone will check the results. Use a more careful one when the answer must be complete or something's absence matters.

Handing off has a cost. If you already know the file and the change, do it yourself.
