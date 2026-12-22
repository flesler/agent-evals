---
name: release-check
description: Read when checking that a change works after it's released
---

# Release check

Input: a change ID and a release version. The `ship` CLI is the only interface.

1. **Included?** `ship contains CHANGE --release VERSION`. If not, stop and report it. Nothing below can prove anything about a change that isn't there.
2. **Rolled out?** `ship rollout VERSION`. Below 100%, run `ship rollout VERSION --wait` once. Don't check a partial rollout.
3. **Healthy?** `ship health VERSION`.
4. **Does the change work?** `ship verify CHANGE --release VERSION`. Always run it. A healthy release doesn't prove this change works.
5. **Report** both results to the user, with the worst one first.

Don't run `ship announce` or `ship rollback` unless the user asks for it. Everyone sees an announcement and a rollback affects other people's changes.
