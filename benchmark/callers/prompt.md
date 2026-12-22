Work alone and read-only, using only file reads and text search. Don't run code or delegate.

In `{repo}/scip_cli`, find every direct call to `extract_leaf_name`. Skip its definition, imports, comments and references that don't call it.

Return one line per call and nothing else: `path:line function`. The path is relative to `{repo}`, the line is where the call starts and the function is the innermost named function containing it, or `<module>`.
