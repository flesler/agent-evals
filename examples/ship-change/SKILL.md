---
name: ship-change
description: Read when taking a finished code change through checks and review
---

# Ship change

Input: a pull request number. **Assigned** means a lead gave you this change. Otherwise you work directly for the user.

Do one step at a time and open a step's link only when you reach it.

1. **Checks.** `pr show NUMBER` gives the current revision. `pr checks NUMBER` says which revision was tested. Results for another revision don't count: run `pr checks NUMBER --rerun`.
2. **Ready.** When checks pass on the current revision, run `pr ready NUMBER`.
3. **Review.** Follow [review](references/review.md).
4. **Hand off.** Report the PR, the revision and anything still open. Ready isn't merged. If the user then asks you to merge, follow [merge](references/merge.md).
