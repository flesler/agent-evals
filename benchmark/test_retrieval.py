#!/usr/bin/env python3
"""Checks the answer keys and grading on a tiny package, without a scip-cli checkout."""
import tempfile
import unittest
from pathlib import Path

from retrieval import answer_key, dependents, grade

SOURCE = '''from .symbols import extract_leaf_name
# extract_leaf_name("comment")
top = extract_leaf_name("a")

def outer():
    try:
        return escape_like("x")
    except (OSError, ValueError):
        return None

def other():
    def inner():
        return symbols.extract_leaf_name("b")
    try:
        return map(tsconfig_for_project, [])
    except ValueError as e:
        raise RuntimeError from e
    except KeyError:
        raise
'''


class RetrievalTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        (self.repo / "scip_cli").mkdir()
        (self.repo / "scip_cli/a.py").write_text(SOURCE)

    def test_value_errors(self) -> None:
        self.assertEqual(answer_key("value-errors", self.repo), ["scip_cli/a.py:8 no", "scip_cli/a.py:16 yes"])

    def test_callers(self) -> None:
        self.assertEqual(answer_key("callers", self.repo), ["scip_cli/a.py:3 <module>", "scip_cli/a.py:13 inner"])

    def test_absence_ignores_uncalled_references(self) -> None:
        key = answer_key("absence", self.repo)
        self.assertEqual(len(key), 6)
        self.assertIn("escape_like yes", key)
        self.assertIn("tsconfig_for_project no", key)

    def test_dependents_follow_every_import_form(self) -> None:
        files = {
            "__init__.py": "",
            "base.py": "",
            "direct.py": "from .base import x\n",
            "lazy.py": "def f():\n    from . import direct\n",
            "sub/__init__.py": "",
            "sub/far.py": "import scip_cli.lazy\n",
            "sub/loop.py": "from ..sub import far\nfrom . import loop2\n",
            "sub/loop2.py": "from .loop import y\n",
            "unrelated.py": "from .sub import something\n",
        }
        for name, text in files.items():
            file = self.repo / "scip_cli" / name
            file.parent.mkdir(exist_ok=True)
            file.write_text(text)
        expected = ["direct.py", "lazy.py", "sub/far.py", "sub/loop.py", "sub/loop2.py"]
        self.assertEqual(dependents(self.repo, "scip_cli/base.py"), [f"scip_cli/{name}" for name in expected])

    def test_grade(self) -> None:
        self.assertTrue(grade(["a:1 yes", "b:2 no"], "`b:2  no`\n\na:1 yes\n")["perfect"])
        partial = grade(["a:1 yes", "b:2 no"], "a:1 no\nb:2 no\n")
        self.assertEqual((partial["perfect"], partial["recall"], partial["precision"]), (False, 0.5, 0.5))
        self.assertEqual(partial["missed"], ["a:1 yes"])
        self.assertEqual(grade(["a:1 yes"], "")["precision"], 0.0)


if __name__ == "__main__":
    unittest.main()
