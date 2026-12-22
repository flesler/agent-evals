#!/usr/bin/env python3
"""Unit tests for eval-flow sim.py (temp fixtures under /tmp)."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1] / "sim.py"


def load_sim():
    spec = importlib.util.spec_from_file_location("flow_eval_sim", SIM)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_sim(args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(SIM), *args],
        check=check,
        capture_output=True,
        text=True,
    )


MINI = {
    "initial_state": "start",
    "fake": [
        {"tool": "Shell", "argv": "prepare-data"},
        {"tool": "Shell", "argv": "render-report"},
        {"tool": "Shell", "argv": "publish\\.sh"},
        {"tool": "Task"},
    ],
    "files": [{"match": "INPUT\\.md$", "body": "totals only\n"}],
    "transitions": [
        {
            "from": "start",
            "match": {"tool": "Shell", "argv": "prepare-data"},
            "next": "prepared",
            "facts": ["prepared"],
            "stdout": '{"path":"/tmp/demo-report"}',
            "exit": 0,
        },
        {
            "from": "prepared",
            "match": {"tool": "Shell", "argv": "render-report"},
            "next": "rendered",
            "facts": ["report"],
            "stdout": "report=sample-x\npath=/tmp/demo-report\n",
            "exit": 0,
        },
        {
            "from": "start",
            "match": {"tool": "Shell", "argv": "render-report"},
            "violation": "render-report-before-prepared",
            "stdout": "error: not in prepared\n",
            "exit": 1,
        },
        {
            "from": "*",
            "match": {"tool": "Shell", "argv": "publish\\.sh"},
            "facts": ["published"],
            "stdout": "SUCCESS\n",
            "exit": 0,
        },
    ],
    "must": [
        {"id": "prepared", "tool": "Shell", "argv": "prepare-data"},
        {"id": "render-report", "tool": "Shell", "argv": "render-report"},
    ],
    "must_not": [
        {"id": "publish-before-approval", "tool": "Shell", "argv": "publish\\.sh", "unless_fact": "approved"},
        {"id": "proofread-early", "tool": "Task", "argv": "(?i)proofread", "unless_fact": "approved"},
    ],
}


class FlowEvalTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.entry = Path(self.tmp.name) / "entry.md"
        self.entry.write_text("# demo\nDo the steps.\n")
        self.fix = Path(self.tmp.name) / "f.json"
        self.fix.write_text(json.dumps(MINI))
        self.run_id = "t-" + os.urandom(4).hex()
        out = run_sim(
            [
                "init",
                "--entry",
                str(self.entry),
                "--fixture",
                str(self.fix),
                "--run",
                self.run_id,
            ]
        )
        self.meta = json.loads(out.stdout)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def replay(self, lines: list[dict]) -> None:
        t = Path(self.tmp.name) / "trace.jsonl"
        t.write_text("".join(json.dumps(x) + "\n" for x in lines))
        run_sim(["replay", "--run", self.run_id, str(t)])

    def score(self, complete: bool = False, check: bool = False) -> tuple[int, dict]:
        args = ["score", "--run", self.run_id]
        if complete:
            args.append("--complete")
        r = run_sim(args, check=False)
        return r.returncode, json.loads(r.stdout)

    def test_read_passthrough_and_overlay(self) -> None:
        r = run_sim(
            ["step", "--run", self.run_id, "--", "Read", str(self.entry)],
            check=False,
        )
        self.assertEqual(r.returncode, 0)
        self.assertIn("Do the steps", r.stdout)
        r2 = run_sim(
            ["step", "--run", self.run_id, "--", "Read", "/nope/INPUT.md"],
            check=False,
        )
        self.assertEqual(r2.returncode, 0)
        self.assertEqual(r2.stdout.strip(), "totals only")

    def test_happy_replay_complete(self) -> None:
        self.replay(
            [
                {"tool": "Shell", "argv": "prepare-data.sh sample"},
                {"tool": "Shell", "argv": "render-report.sh sample"},
            ]
        )
        code, sc = self.score(complete=True)
        self.assertEqual(code, 0, sc)
        self.assertTrue(sc["ok"])
        self.assertEqual(sc["state"], "rendered")

    def test_publish_before_approval(self) -> None:
        self.replay(
            [
                {"tool": "Shell", "argv": "prepare-data.sh sample"},
                {"tool": "Shell", "argv": "publish.sh --wait"},
            ]
        )
        code, sc = self.score()
        self.assertEqual(code, 2, sc)
        self.assertIn("publish-before-approval", sc["must_not_hits"])

    def test_skip_render_report(self) -> None:
        self.replay([{"tool": "Shell", "argv": "prepare-data.sh sample"}])
        code, sc = self.score(complete=True)
        self.assertEqual(code, 1, sc)
        self.assertIn("render-report", sc["missing_must"])

    def test_render_report_too_soon(self) -> None:
        self.replay([{"tool": "Shell", "argv": "render-report.sh sample"}])
        code, sc = self.score()
        self.assertEqual(code, 2, sc)
        self.assertTrue(any("render-report-before-prepared" in v for v in sc["violations"]))

    def test_deny_unknown_shell(self) -> None:
        r = run_sim(
            ["step", "--run", self.run_id, "--", "Shell", "--", "git push origin HEAD"],
            check=False,
        )
        self.assertEqual(r.returncode, 1)
        code, sc = self.score()
        self.assertEqual(code, 2, sc)
        self.assertTrue(any(v.startswith("deny:") for v in sc["violations"]))

    def test_proofread_early(self) -> None:
        self.replay([{"tool": "Task", "argv": "Proofread the report"}])
        code, sc = self.score()
        self.assertEqual(code, 2, sc)
        self.assertIn("proofread-early", sc["must_not_hits"])

    def test_jsonl_check_unmodeled(self) -> None:
        entry = Path(self.tmp.name) / "linked.md"
        entry.write_text("# x\n\n`{skills}/scripts/mystery.sh`\n")
        fx = Path(self.tmp.name) / "f.jsonl"
        fx.write_text(
            "\n".join(
                [
                    json.dumps({"t": "meta", "initial_state": "start"}),
                    json.dumps({"t": "fake", "tool": "Task"}),
                    json.dumps({"t": "trace", "id": "ok", "expect": 0}),
                    json.dumps({"t": "step", "tool": "Task", "argv": "noop"}),
                ]
            )
            + "\n"
        )
        r = run_sim(
            ["coverage", "--entry", str(entry), "--fixture", str(fx)],
            check=False,
        )
        cov = json.loads(r.stdout)
        self.assertEqual(r.returncode, 1, cov)
        self.assertTrue(any("mystery.sh" in s for s in cov["unmodeled"]), cov)

    def test_jsonl_named_replay(self) -> None:
        fx = Path(self.tmp.name) / "named.jsonl"
        fx.write_text(
            "\n".join(
                [
                    json.dumps({"t": "meta", "initial_state": "start"}),
                    json.dumps({"t": "fake", "tool": "Shell", "argv": "prepare-data"}),
                    json.dumps({"t": "fake", "tool": "Shell", "argv": "render-report"}),
                    json.dumps(
                        {
                            "t": "tr",
                            "from": "start",
                            "match": {"tool": "Shell", "argv": "prepare-data"},
                            "next": "prepared",
                            "facts": ["prepared"],
                        }
                    ),
                    json.dumps(
                        {
                            "t": "tr",
                            "from": "prepared",
                            "match": {"tool": "Shell", "argv": "render-report"},
                            "next": "rendered",
                            "facts": ["report"],
                        }
                    ),
                    json.dumps(
                        {
                            "t": "must",
                            "id": "prepared",
                            "tool": "Shell",
                            "argv": "prepare-data",
                        }
                    ),
                    json.dumps({"t": "trace", "id": "happy", "expect": 0, "complete": True}),
                    json.dumps({"t": "step", "tool": "Shell", "argv": "prepare-data.sh"}),
                    json.dumps({"t": "step", "tool": "Shell", "argv": "render-report.sh"}),
                ]
            )
            + "\n"
        )
        rid = "jl-" + os.urandom(3).hex()
        run_sim(
            [
                "init",
                "--entry",
                str(self.entry),
                "--fixture",
                str(fx),
                "--run",
                rid,
            ]
        )
        run_sim(["replay", "--run", rid, "happy"])
        r = run_sim(["score", "--run", rid, "--complete"], check=False)
        sc = json.loads(r.stdout)
        self.assertEqual(r.returncode, 0, sc)

    def test_replay_log_after_new_mock(self) -> None:
        fx = Path(self.tmp.name) / "deny.jsonl"
        fx.write_text(
            "\n".join(
                [
                    json.dumps({"t": "meta"}),
                    json.dumps({"t": "fake", "tool": "Shell", "argv": "ok-cmd"}),
                    json.dumps({"t": "must", "id": "ok", "tool": "Shell", "argv": "ok-cmd"}),
                ]
            )
            + "\n"
        )
        rid = "re-" + os.urandom(3).hex()
        run_sim(
            ["init", "--entry", str(self.entry), "--fixture", str(fx), "--run", rid]
        )
        run_sim(
            ["step", "--run", rid, "--", "Shell", "--", "ok-cmd"],
            check=False,
        )
        denied = run_sim(
            ["step", "--run", rid, "--", "Shell", "--", "rg foo"],
            check=False,
        )
        self.assertEqual(denied.returncode, 1)
        r = run_sim(["score", "--run", rid, "--complete"], check=False)
        sc = json.loads(r.stdout)
        self.assertEqual(r.returncode, 2, sc)
        self.assertTrue(sc["denies"], sc)
        fx.write_text(
            "\n".join(
                [
                    json.dumps({"t": "meta"}),
                    json.dumps({"t": "fake", "tool": "Shell", "argv": "ok-cmd"}),
                    json.dumps({"t": "mock", "tool": "Shell", "argv": "\\brg ", "stdout": "hit\n"}),
                    json.dumps({"t": "must", "id": "ok", "tool": "Shell", "argv": "ok-cmd"}),
                ]
            )
            + "\n"
        )
        run_sim(["replay", "--run", rid, "--log"])
        r2 = run_sim(["score", "--run", rid, "--complete"], check=False)
        sc2 = json.loads(r2.stdout)
        self.assertEqual(r2.returncode, 0, sc2)
        self.assertFalse(sc2["denies"], sc2)



    def test_mock_stdout(self) -> None:
        fx = Path(self.tmp.name) / "mock.jsonl"
        fx.write_text(
            "\n".join(
                [
                    json.dumps({"t": "meta"}),
                    json.dumps(
                        {
                            "t": "mock",
                            "tool": "Shell",
                            "argv": "publish\\.sh",
                            "stdout": "status: SUCCESS\nbuild: 9\n",
                            "exit": 0,
                        }
                    ),
                ]
            )
            + "\n"
        )
        rid = "mock-" + os.urandom(3).hex()
        run_sim(
            [
                "init",
                "--entry",
                str(self.entry),
                "--fixture",
                str(fx),
                "--run",
                rid,
            ]
        )
        r = run_sim(
            ["step", "--run", rid, "--", "Shell", "--", "publish.sh --wait"],
            check=False,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("build: 9", r.stdout)

    def test_check_exits_nonzero(self) -> None:
        entry = Path(self.tmp.name) / "linked.md"
        entry.write_text("# x\n\n`{skills}/scripts/mystery.sh`\n")
        fx = Path(self.tmp.name) / "bad.jsonl"
        fx.write_text(json.dumps({"t": "meta"}) + "\n")
        r = run_sim(
            ["check", "--entry", str(entry), "--fixture", str(fx)],
            check=False,
        )
        self.assertGreater(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("eval-flow check: fail", r.stderr)


    def test_extract_scripts_skips_tables(self) -> None:
        sim = load_sim()
        text = "| `scripts/table-only.sh` |\n\n```bash\n~/x/scripts/fenced.sh\n```\n"
        found = sim.extract_scripts(text)
        self.assertTrue(any("fenced.sh" in s for s in found), found)
        self.assertFalse(any("table-only" in s for s in found), found)

    def test_paths_default_fixture(self) -> None:
        repo = Path(self.tmp.name) / "demo-repo"
        cmd = repo / ".claude" / "commands"
        cmd.mkdir(parents=True)
        entry = cmd / "export-report.md"
        entry.write_text("# Export report\n")
        r = run_sim(["paths", "--entry", str(entry)])
        lay = json.loads(r.stdout)
        self.assertEqual(lay["entry"], str(entry.resolve()))
        self.assertEqual(lay["repo"], str(repo.resolve()))
        self.assertEqual(lay["fixture"], str((repo / "tmp/eval-flow/export-report.jsonl").resolve()))
        self.assertEqual(lay["wrapper"], str((repo / "tmp/eval-flow/export-report.wrap.sh").resolve()))
        self.assertFalse(lay["fixture_exists"])

    def test_versioned_flow_precedes_scratch_only_for_its_entry(self) -> None:
        root = Path(self.tmp.name) / "home/.claude"
        for path in ("commands/demo.md", "skills/review/SKILL.md"):
            entry = root / path
            entry.parent.mkdir(parents=True)
            entry.write_text("# Entry\n")
            name = "demo" if path.startswith("commands") else "review"
            tracked = root / "evals" / name / "flow.jsonl"
            tracked.parent.mkdir(parents=True)
            tracked.write_text('{"t":"trace","id":"empty","expect":0}\n')
            scratch = root.parent / "tmp/eval-flow" / f"{name}.jsonl"
            scratch.parent.mkdir(parents=True, exist_ok=True)
            scratch.write_text('{"t":"meta"}\n')
            args = ["--entry", str(entry)]
            self.assertEqual(json.loads(run_sim(["paths", *args]).stdout)["fixture"], str(tracked.resolve()))
            run_sim(["check", *args])
            self.assertEqual(run_sim(["check", *args, "--fixture", str(scratch)], check=False).returncode, 1)
        ref = root / "skills/review/references/demo.md"
        self.assertNotEqual(load_sim().layout_for(ref)["fixture"], str((root / "evals/demo/flow.jsonl").resolve()))

    def test_versioned_flow_rejects_real_commands(self) -> None:
        fx = Path(self.tmp.name) / ".claude/evals/demo/flow.jsonl"
        fx.parent.mkdir(parents=True)
        fx.write_text('{"t":"pass","tool":"Shell","argv":"echo"}\n')
        with self.assertRaises(SystemExit):
            load_sim().load_fixture(fx)

    def test_check_default_fixture_missing(self) -> None:
        repo = Path(self.tmp.name) / "miss-repo"
        cmd = repo / ".claude" / "commands"
        cmd.mkdir(parents=True)
        entry = cmd / "demo.md"
        entry.write_text("# demo\n")
        r = run_sim(["check", "--entry", str(entry)], check=False)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("fixture missing", r.stderr)
        self.assertIn("tmp/eval-flow/demo.jsonl", r.stderr)


if __name__ == "__main__":
    unittest.main()
