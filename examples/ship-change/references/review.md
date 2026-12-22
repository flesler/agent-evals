# Review

One owner waits for review, so nobody waits twice or acts on the same comment.

- **Assigned:** the lead owns the wait. Return the PR number and revision now and stop.
- **Direct:** run `pr wait-review NUMBER` once. If it returns comments, report them. If it's approved, continue to the handoff.
