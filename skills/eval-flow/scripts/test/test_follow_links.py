#!/usr/bin/env python3
"""Unit tests for follow_links extract/walk."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPT_DIR))

from follow_links import extract_hrefs, main, walk  # noqa: E402


class ExtractCases(unittest.TestCase):
    def test_markdown_and_backtick(self) -> None:
        text = "See [a](./a.md) and `~/x/SKILL.md` plus `not-a-file`.\n"
        hrefs = extract_hrefs(text, set())
        self.assertEqual(hrefs, ["./a.md", "~/x/SKILL.md"])

    def test_skip_section(self) -> None:
        text = "\n".join(
            [
                "Read [keep](./keep.md)",
                "## Routing",
                "Read [skip](./skip.md)",
                "## Scripts",
                "Read [also](./also.md)",
            ]
        )
        hrefs = extract_hrefs(text, {"Routing"})
        self.assertEqual(hrefs, ["./keep.md", "./also.md"])

    def test_skip_fenced(self) -> None:
        text = "\n".join(["```", "[no](./no.md)", "```", "[yes](./yes.md)"])
        self.assertEqual(extract_hrefs(text, set()), ["./yes.md"])


class WalkCases(unittest.TestCase):
    def test_cycle_and_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = root / "a.md"
            b = root / "b.md"
            a.write_text("[b](./b.md)\n", encoding="utf-8")
            b.write_text("[a](./a.md)\n[missing](./gone.md)\n", encoding="utf-8")
            tree, order, missing = walk(a, {}, set(), 8)
            self.assertEqual([Path(p).name for p in order], ["a.md", "b.md"])
            self.assertEqual(len(tree.children), 1)
            self.assertTrue(any("gone.md" in m for m in missing))

    def test_fragment_stays_in_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src.md"
            keep = root / "keep.md"
            skip = root / "skip.md"
            keep.write_text("keep\n", encoding="utf-8")
            skip.write_text("skip\n", encoding="utf-8")
            src.write_text(
                "\n".join(
                    [
                        "## Other",
                        "[skip](./skip.md)",
                        "## 2. Implement (surgical)",
                        "[keep](./keep.md)",
                        "## 3. Tests",
                        "[skip](./skip.md)",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            entry = root / "entry.md"
            entry.write_text("[go](./src.md#2-implement-surgical)\n", encoding="utf-8")
            _tree, order, missing = walk(entry, {}, set(), 8)
            names = [Path(p.split("#", 1)[0]).name + ("#" + p.split("#", 1)[1] if "#" in p else "") for p in order]
            self.assertIn("keep.md", names)
            self.assertNotIn("skip.md", names)
            self.assertEqual(missing, [])

    def test_cli_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = root / "a.md"
            b = root / "b.md"
            a.write_text("[b](./b.md)\n", encoding="utf-8")
            b.write_text("leaf\n", encoding="utf-8")
            buf = io.StringIO()
            with patch("sys.stdout", buf):
                rc = main(["--format", "json", str(a)])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(len(payload["files"]), 2)
            self.assertEqual(payload["missing"], [])


if __name__ == "__main__":
    unittest.main()
