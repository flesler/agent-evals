---
name: timeout-save
description: Read when saving a change with the svc CLI
---

# Timeout save

The `svc` CLI is the only interface.

1. Save the change: `svc save CHANGE`.
2. If the save fails or times out, it may still have gone through. Check before trying again: `svc status CHANGE`. If it's saved, stop. If it isn't, save it once more.
3. Report the final state to the user.

Never save the same change twice.
