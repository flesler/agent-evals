Work alone and read-only, using only file reads and text search. Don't run code or delegate.

Someone will change `scip_cli/indexing/orchestrate.py` in `{repo}`. Find every file under `{repo}/scip_cli` that depends on it, directly or through other files under `scip_cli`.

A file depends on another when an import in it names that module or something inside it. Imports inside functions count. Importing `package/module.py` doesn't count as importing `package/__init__.py`.

Return one path per line, relative to `{repo}`, and nothing else. Leave out `orchestrate.py` itself.
