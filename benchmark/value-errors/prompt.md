Work alone and read-only, using only file reads and text search. Don't run code or delegate.

In `{repo}/scip_cli`, find every `except` clause that catches `ValueError`, by itself or in a tuple. Look at the first statement in its body: is it a `raise`?

Return one line per clause and nothing else: `path:line yes|no`. The path is relative to `{repo}` and the line is where `except` appears.
