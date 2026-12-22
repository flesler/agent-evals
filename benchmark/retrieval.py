#!/usr/bin/env python3
"""Code-search benchmark for agents. The answer key comes from Python's parser, not a model.

  retrieval.py prompt TASK --repo DIR           print the prompt to give the agent
  retrieval.py key TASK --repo DIR              print the answer key (never show it to the agent)
  retrieval.py grade TASK --repo DIR ANSWER     score a saved answer; exit 0 only if it's perfect

Tasks: value-errors, callers, absence, blast-radius. DIR is a checkout of https://github.com/flesler/scip-cli at COMMIT.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterator

COMMIT = "3e8fccf4f83af6d2b7b90d897e3fb887c558053f"
HERE = Path(__file__).resolve().parent
CALLERS_TARGET = "extract_leaf_name"
CHANGED_FILE = "scip_cli/indexing/orchestrate.py"
TASKS = ["value-errors", "callers", "absence", "blast-radius"]
PROMPT_ITEM = re.compile(r"^- `(\w+)`$", re.M)


def nodes(repo: Path) -> Iterator[tuple[str, ast.AST, str]]:
    """Yield (relative path, node, innermost enclosing function) for the package."""

    def walk(node: ast.AST, path: str, function: str) -> Iterator[tuple[str, ast.AST, str]]:
        for child in ast.iter_child_nodes(node):
            yield path, child, function
            is_function = isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            yield from walk(child, path, child.name if is_function else function)

    for file in sorted((repo / "scip_cli").rglob("*.py")):
        yield from walk(ast.parse(file.read_text(encoding="utf-8")), file.relative_to(repo).as_posix(), "<module>")


def called_name(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    if isinstance(node.func, ast.Name):
        return node.func.id
    return node.func.attr if isinstance(node.func, ast.Attribute) else None


def catches_value_error(node: ast.AST) -> bool:
    if not isinstance(node, ast.ExceptHandler) or node.type is None:
        return False
    types = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
    return any(isinstance(t, ast.Name) and t.id == "ValueError" for t in types)


def imported_files(repo: Path, path: str, node: ast.AST) -> set[str]:
    """Files under the package that one import statement names."""

    def file_for(parts: list[str]) -> str | None:
        for candidate in ("/".join(parts) + ".py", "/".join([*parts, "__init__.py"])):
            if parts and (repo / candidate).is_file():
                return candidate
        return None

    if isinstance(node, ast.Import):
        targets = [file_for(alias.name.split(".")) for alias in node.names]
    elif isinstance(node, ast.ImportFrom):
        package = path.split("/")[: -node.level] if node.level else []
        base = package + (node.module.split(".") if node.module else [])
        targets = [file_for([*base, alias.name]) or file_for(base) for alias in node.names]
    else:
        targets = []
    return {target for target in targets if target}


def dependents(repo: Path, changed: str) -> list[str]:
    importers: dict[str, set[str]] = {}
    for path, node, _ in nodes(repo):
        for target in imported_files(repo, path, node):
            importers.setdefault(target, set()).add(path)
    found: set[str] = set()
    queue = [changed]
    while queue:
        new = importers.get(queue.pop(), set()) - found
        found |= new
        queue.extend(new)
    return sorted(found - {changed})


def answer_key(task: str, repo: Path) -> list[str]:
    if task == "value-errors":
        return [
            f"{path}:{node.lineno} {'yes' if isinstance(node.body[0], ast.Raise) else 'no'}"
            for path, node, _ in nodes(repo)
            if catches_value_error(node)
        ]
    if task == "callers":
        return [f"{path}:{node.lineno} {fn}" for path, node, fn in nodes(repo) if called_name(node) == CALLERS_TARGET]
    if task == "blast-radius":
        return dependents(repo, CHANGED_FILE)
    called = {called_name(node) for _, node, _ in nodes(repo)}
    names = PROMPT_ITEM.findall((HERE / task / "prompt.md").read_text())
    return [f"{name} {'yes' if name in called else 'no'}" for name in names]


def grade(expected: list[str], answer: str) -> dict:
    """Compare whole lines. A right location with a wrong label is one miss and one extra."""
    lines = [" ".join(line.replace("`", "").split()) for line in answer.splitlines()]
    got = {line for line in lines if line}
    want = set(expected)
    right = len(want & got)
    return {
        "perfect": got == want,
        "recall": round(right / len(want), 3) if want else 1.0,
        "precision": round(right / len(got), 3) if got else 0.0,
        "missed": sorted(want - got),
        "extra": sorted(got - want),
    }


def check_commit(repo: Path) -> None:
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True).stdout.strip()

    if git("rev-parse", "HEAD") != COMMIT or git("status", "--porcelain", "--", "scip_cli"):
        raise SystemExit(f"{repo} must be a clean checkout of {COMMIT}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["prompt", "key", "grade"])
    parser.add_argument("task", choices=TASKS)
    parser.add_argument("answer", nargs="?", type=Path)
    parser.add_argument("--repo", required=True, type=Path)
    args = parser.parse_intermixed_args()
    repo = args.repo.expanduser().resolve()
    check_commit(repo)

    if args.command == "prompt":
        print((HERE / args.task / "prompt.md").read_text().replace("{repo}", str(repo)), end="")
        return 0
    expected = answer_key(args.task, repo)
    if args.command == "key":
        print("\n".join(expected))
        return 0
    if args.answer is None:
        parser.error("grade needs an ANSWER file")
    result = grade(expected, args.answer.read_text())
    print(json.dumps(result, indent=2))
    return 0 if result["perfect"] else 1


if __name__ == "__main__":
    sys.exit(main())
