#!/usr/bin/env python3
"""Walk markdown links from an entry file (what an agent would Read if they follow everything).

Examples:
  follow_links.py path/to/planning.md
  follow_links.py --format list path/to/export-report.md
  follow_links.py --skip-section Routing --skip-section Related entry.md
  follow_links.py --map '{skills}=/path/.claude/skills' --json entry.md
  # A `file.md#heading-slug` link only follows that section (GitHub slug).
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

MD_LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
BACKTICK = re.compile(r"`([^`]+)`")
HEADING = re.compile(r"^(#{2,6})\s+(\S.*?)\s*$")
SKIP_SCHEMES = ("http://", "https://", "mailto:", "tel:", "javascript:", "data:", "ftp://", "mdc:")
READ_SUFFIXES = {".md", ".mdc"}


@dataclass
class Node:
    path: Path
    children: list[Node] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def fail(msg: str, code: int = 1) -> None:
    log.error(msg)
    raise SystemExit(code)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("root", type=Path, help="Entry markdown file")
    p.add_argument(
        "--format",
        choices=["tree", "list", "both", "json"],
        default="both",
        help="Output shape (default both: tree then flat list)",
    )
    p.add_argument(
        "--skip-section",
        action="append",
        default=[],
        metavar="HEADING",
        help="Do not follow links under this ## heading (repeatable). Case-insensitive.",
    )
    p.add_argument(
        "--map",
        action="append",
        default=[],
        metavar="TOKEN=PATH",
        help="Expand {token} in hrefs, e.g. '{skills}=/repo/.claude/skills'",
    )
    p.add_argument("--max-depth", type=int, default=32, help="Stop recursing after N hops")
    p.add_argument(
        "--skip-from",
        action="append",
        default=[],
        metavar="TEXT",
        help="Ignore this line and the rest of the file when TEXT appears (repeatable). Case-insensitive.",
    )
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def parse_maps(raw: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in raw:
        if "=" not in item:
            fail(f"bad --map (want TOKEN=PATH): {item}")
        token, path = item.split("=", 1)
        out[token] = path
    return out


def split_href(href: str) -> tuple[str, str]:
    href = href.strip()
    if href.startswith("<") and href.endswith(">"):
        href = href[1:-1]
    if " " in href and (href.endswith('"') or href.endswith("'")):
        href = href.rsplit(" ", 1)[0]
    path, _, rest = href.partition("#")
    fragment = rest.split("?", 1)[0].strip()
    path = path.split("?", 1)[0].strip()
    return path, fragment


def github_slug(title: str) -> str:
    s = title.strip().lower()
    s = re.sub(r"[^\w\s-]", "", s, flags=re.UNICODE)
    s = re.sub(r"\s+", "-", s).strip("-")
    return s


def slice_by_fragment(text: str, fragment: str) -> str | None:
    want = fragment.lower()
    lines = text.splitlines(keepends=True)
    start: int | None = None
    start_level: int | None = None
    for i, line in enumerate(lines):
        hm = HEADING.match(line.rstrip("\n"))
        if not hm:
            continue
        level = len(hm.group(1))
        slug = github_slug(hm.group(2))
        if start is None:
            if slug == want:
                start = i
                start_level = level
            continue
        if start_level is not None and level <= start_level:
            return "".join(lines[start:i])
    if start is not None:
        return "".join(lines[start:])
    return None


def normalize_href(href: str) -> str:
    path, fragment = split_href(href)
    if fragment:
        return f"{path}#{fragment}"
    return path


def should_skip_href(href: str, maps: dict[str, str]) -> bool:
    path, _frag = split_href(href)
    if not path or path in {".", "..", "...", "…", "target", "path", "url"}:
        return True
    lower = path.lower()
    if lower.startswith(SKIP_SCHEMES):
        return True
    if "{" in path:
        return not any(token in path for token in maps)
    return False


def expand_href(href: str, maps: dict[str, str]) -> str:
    if href.startswith("~/"):
        href = str(Path.home() / href[2:])
    elif href == "~":
        href = str(Path.home())
    for token, path in maps.items():
        href = href.replace(token, path)
    return href


def looks_like_read_target(href: str) -> bool:
    base = href.split("#", 1)[0]
    suffix = Path(base).suffix.lower()
    name = Path(base).name
    if suffix in READ_SUFFIXES:
        return True
    return name in {"SKILL.md", "SKILL.mdc"}


def extract_hrefs(
    text: str,
    skip_headings: set[str],
    skip_from: set[str] | None = None,
) -> list[str]:
    skip_lc = {h.lower() for h in skip_headings}
    from_lc = {h.lower() for h in (skip_from or set()) if h}
    skipping = False
    skip_rest = False
    found: list[str] = []
    seen: set[str] = set()
    in_fence = False
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if from_lc and any(m in line.lower() for m in from_lc):
            skip_rest = True
            skipping = True
            continue
        hm = HEADING.match(line)
        if hm:
            level = len(hm.group(1))
            title = hm.group(2).strip().lower()
            if level == 2:
                skipping = skip_rest or title in skip_lc
            continue
        if skipping:
            continue
        for match in MD_LINK.finditer(line):
            raw = normalize_href(match.group(1))
            if raw and raw not in seen:
                seen.add(raw)
                found.append(raw)
        for match in BACKTICK.finditer(line):
            raw = normalize_href(match.group(1))
            if looks_like_read_target(raw) and ("/" in raw or raw.startswith("~") or raw.startswith("{")):
                if raw not in seen:
                    seen.add(raw)
                    found.append(raw)
    return found


def resolve_href(base_dir: Path, href: str, maps: dict[str, str]) -> tuple[Path | None, str]:
    path_s, fragment = split_href(href)
    expanded = expand_href(path_s, maps)
    if not expanded:
        return None, fragment
    path = Path(expanded).expanduser()
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    else:
        path = path.resolve()
    return path, fragment


def walk(
    root: Path,
    maps: dict[str, str],
    skip_headings: set[str],
    max_depth: int,
    skip_from: set[str] | None = None,
) -> tuple[Node, list[str], list[str]]:
    root = root.resolve()
    if not root.is_file():
        fail(f"not a file: {root}")
    visited: set[tuple[Path, str]] = set()
    missing: list[str] = []
    order: list[str] = []

    def rec(path: Path, depth: int, fragment: str = "") -> Node:
        node = Node(path=path)
        order.append(str(path) + (f"#{fragment}" if fragment else ""))
        if depth >= max_depth:
            return node
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            missing.append(f"{path}: {exc}")
            return node
        if fragment:
            sliced = slice_by_fragment(text, fragment)
            if sliced is not None:
                text = sliced
        for href in extract_hrefs(text, skip_headings, skip_from):
            if should_skip_href(href, maps):
                continue
            resolved, child_frag = resolve_href(path.parent, href, maps)
            if resolved is None:
                continue
            if resolved.suffix.lower() not in READ_SUFFIXES and resolved.name not in {"SKILL.md", "SKILL.mdc"}:
                continue
            if not resolved.is_file():
                missing.append(f"{path} -> {href}")
                node.missing.append(href)
                continue
            key = (resolved, child_frag)
            if key in visited:
                continue
            visited.add(key)
            node.children.append(rec(resolved, depth + 1, child_frag))
        return node

    visited.add((root, ""))
    tree = rec(root, 0)
    return tree, order, missing


def print_tree(node: Node, prefix: str = "", is_last: bool = True, is_root: bool = True) -> None:
    label = str(node.path)
    if is_root:
        print(label)
    else:
        branch = "└── " if is_last else "├── "
        print(f"{prefix}{branch}{label}")
    child_prefix = "" if is_root else prefix + ("    " if is_last else "│   ")
    for i, child in enumerate(node.children):
        print_tree(child, child_prefix, i == len(node.children) - 1, False)


def node_to_json(node: Node) -> dict:
    return {
        "path": str(node.path),
        "children": [node_to_json(c) for c in node.children],
        "missing": node.missing,
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING, format="%(message)s")
    maps = parse_maps(args.map)
    tree, order, missing = walk(
        args.root,
        maps,
        set(args.skip_section),
        args.max_depth,
        set(args.skip_from),
    )
    if args.format == "json":
        payload = {"root": str(tree.path), "files": order, "missing": missing, "tree": node_to_json(tree)}
        print(json.dumps(payload, separators=(",", ":")))
        return 0
    if args.format in {"tree", "both"}:
        print_tree(tree)
        if args.format == "both":
            print()
    if args.format in {"list", "both"}:
        for path in order:
            print(path)
    for item in missing:
        print(f"missing: {item}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
