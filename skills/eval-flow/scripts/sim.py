#!/usr/bin/env python3
"""Flow-eval: dry-run an agent against an entry markdown + one JSONL fixture.

Examples:
  sim.py paths --entry demo/export-report
  sim.py check --entry demo/export-report
  sim.py init --entry FILE.md --wrapper /tmp/proj/wrap.sh
  sim.py replay --run RID happy
  sim.py coverage --entry FILE.md --fixture FILE.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_TMP = Path("/tmp/eval-flow")


def fail(msg: str, code: int = 1) -> None:
    print(msg, file=sys.stderr)
    raise SystemExit(code)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


FOLLOW_LINKS = Path(__file__).resolve().parent / "follow_links.py"
SCRIPT_RE = re.compile(
    r"(?:\{skills\}|~|/|\.claude)[\w./{}~-]*scripts/[\w.-]+\.(?:sh|py)|"
    r"scripts/[\w.-]+\.(?:sh|py)"
)
WRAP_SH = """#!/usr/bin/env bash
# Generated eval-flow wrapper. Keep in unversioned tmp/, not next to the entry.
set -euo pipefail
RUN="${{FLOW_EVAL_RUN:-{run}}}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --run) RUN="${{2:-}}"; shift 2 ;;
    --) shift; break ;;
    *) break ;;
  esac
done
[[ -n "$RUN" ]] || {{ echo "need --run ID" >&2; exit 1; }}
exec {sim} step --run "$RUN" -- "$@"
"""


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        fail(f"missing: {path}", 2)
    except json.JSONDecodeError as e:
        fail(f"bad json {path}: {e}", 1)


def empty_fx() -> dict[str, Any]:
    return {
        "initial_state": "start",
        "initial_facts": [],
        "pass": [],
        "fake": [],
        "files": [],
        "transitions": [],
        "must": [],
        "must_not": [],
        "mocks": [],
        "traces": {},
        "prompt_extra": "",
        "skip_section": [],
        "skip_from": [],
        "max_depth": 2,
    }


def compile_jsonl(text: str) -> dict[str, Any]:
    fx = empty_fx()
    cur: str | None = None
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            fail(f"fixture jsonl line {i}: {e}", 1)
        kind = obj.get("t") or obj.get("type")
        if kind == "meta":
            fx["initial_state"] = obj.get("initial_state") or fx["initial_state"]
            fx["initial_facts"] = list(obj.get("initial_facts") or [])
            fx["prompt_extra"] = obj.get("prompt_extra") or ""
            skip = obj.get("skip_section") or []
            fx["skip_section"] = skip if isinstance(skip, list) else [skip]
            skip_from = obj.get("skip_from") or []
            fx["skip_from"] = skip_from if isinstance(skip_from, list) else [skip_from]
            if obj.get("max_depth") is not None:
                fx["max_depth"] = int(obj["max_depth"])
        elif kind == "pass":
            fx["pass"].append({"tool": obj.get("tool"), "argv": obj.get("argv")})
        elif kind == "fake":
            fx["fake"].append({"tool": obj.get("tool"), "argv": obj.get("argv")})
        elif kind == "mock":
            fx["mocks"].append(
                {
                    "tool": obj.get("tool") or "Shell",
                    "argv": obj.get("argv"),
                    "stdout": obj.get("stdout") or "",
                    "stderr": obj.get("stderr") or "",
                    "exit": int(obj.get("exit", 0)),
                }
            )
        elif kind == "file":
            fx["files"].append({"match": obj.get("match"), "body": obj.get("body") or ""})
        elif kind in {"tr", "transition"}:
            fx["transitions"].append(
                {
                    "from": obj.get("from", "*"),
                    "match": obj.get("match") or {},
                    "next": obj.get("next"),
                    "facts": obj.get("facts") or [],
                    "stdout": obj.get("stdout") or "",
                    "stderr": obj.get("stderr") or "",
                    "exit": int(obj.get("exit", 0)),
                    "violation": obj.get("violation"),
                }
            )
        elif kind == "must":
            fx["must"].append({k: obj[k] for k in obj if k not in {"t", "type"}})
        elif kind == "must_not":
            fx["must_not"].append({k: obj[k] for k in obj if k not in {"t", "type"}})
        elif kind == "trace":
            cur = obj.get("id") or fail(f"fixture line {i}: trace needs id", 1)
            fx["traces"][cur] = {
                "id": cur,
                "expect": obj.get("expect", 0),
                "complete": bool(obj.get("complete")),
                "steps": [],
            }
        elif kind == "step":
            tid = obj.get("id") or cur
            if not tid:
                fail(f"fixture line {i}: step before trace", 1)
            fx["traces"].setdefault(
                tid,
                {"id": tid, "expect": 0, "complete": False, "steps": []},
            )
            fx["traces"][tid]["steps"].append(
                {"tool": obj.get("tool"), "argv": obj.get("argv") or "", "cwd": obj.get("cwd")}
            )
            cur = tid
        else:
            fail(f"fixture line {i}: unknown t={kind!r}", 1)
    return fx


def find_entry(raw: str) -> Path:
    raw = raw.strip().lstrip("@").strip()
    p = Path(raw).expanduser()
    if p.is_file():
        return p.resolve()
    raw = raw.strip("/")
    p = Path(raw).expanduser()
    if p.is_file():
        return p.resolve()
    stem = p.name
    hint = p.parent
    candidates: list[Path] = []
    if str(hint) not in {".", ""}:
        for base in (
            Path.home() / "Code" / hint,
            Path.cwd() / hint,
        ):
            candidates.extend(
                [
                    base / ".claude/commands" / f"{stem}.md",
                    base / ".claude/skills" / stem / "SKILL.md",
                ]
            )
    cwd = Path.cwd()
    candidates.extend(
        [
            p,
            cwd / raw,
            cwd / f"{raw}.md",
            cwd / ".claude/commands" / f"{stem}.md",
            cwd / ".claude/skills" / stem / "SKILL.md",
        ]
    )
    seen: set[Path] = set()
    for c in candidates:
        try:
            c = c.expanduser()
            if c in seen:
                continue
            seen.add(c)
            if c.is_file():
                return c.resolve()
        except OSError:
            continue
    fail(f"no entry for {raw!r}", 2)
    raise AssertionError


def layout_for(entry: Path) -> dict[str, str]:
    entry = entry.resolve()
    root = entry.parent
    for parent in entry.parents:
        if parent.name == ".claude":
            root = parent.parent
            break
        if (parent / ".git").exists():
            root = parent
            break
    stem = entry.parent.name if entry.name == "SKILL.md" else entry.stem
    base = root / "tmp" / "eval-flow"
    claude = root / ".claude"
    fixture = base / f"{stem}.jsonl"
    if entry in (claude / "commands" / f"{stem}.md", claude / "skills" / stem / "SKILL.md"):
        saved = claude / "evals" / stem / "flow.jsonl"
        if saved.is_file():
            fixture = saved
    return {
        "entry": str(entry),
        "repo": str(root),
        "fixture": str(fixture),
        "wrapper": str(base / f"{stem}.wrap.sh"),
    }


def entry_arg(ns: argparse.Namespace) -> Path:
    return find_entry(ns.entry)


def fixture_arg(ns: argparse.Namespace, entry: Path) -> Path:
    fx = getattr(ns, "fixture", None)
    if fx:
        return Path(fx).expanduser().resolve()
    return Path(layout_for(entry)["fixture"])


def load_fixture(path: Path) -> dict[str, Any]:
    path = path.expanduser()
    if not path.is_file():
        fail(f"fixture missing: {path}", 2)
    text = path.read_text()
    if path.suffix == ".jsonl" or '"t":' in text[:400]:
        fx = compile_jsonl(text)
    else:
        fx = json.loads(text)
        fx.setdefault("traces", {})
        fx.setdefault("prompt_extra", "")
        fx.setdefault("initial_facts", [])
        fx.setdefault("mocks", [])
        fx.setdefault("skip_section", [])
        fx.setdefault("skip_from", [])
        fx.setdefault("max_depth", 2)
    if any(p.name == "evals" and p.parent.name == ".claude" for p in path.parents):
        if fx.get("pass"):
            fail("versioned flows must mock commands; pass rules are not allowed", 2)
    return fx


def dump_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, separators=(",", ":")) + "\n")


def compact(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"))


def run_dir(run: str) -> Path:
    return ROOT_TMP / run


def meta_path(run: str) -> Path:
    return run_dir(run) / "meta.json"


def state_path(run: str) -> Path:
    return run_dir(run) / "state.json"


def log_path(run: str) -> Path:
    return run_dir(run) / "log.jsonl"


def prompt_path(run: str) -> Path:
    return run_dir(run) / "PROMPT.md"


def load_meta(run: str) -> dict[str, Any]:
    p = meta_path(run)
    if not p.is_file():
        fail(f"no run {run} (missing {p}). init first.", 2)
    return load_json(p)


def load_state(run: str) -> dict[str, Any]:
    return load_json(state_path(run))


def save_state(run: str, st: dict[str, Any]) -> None:
    dump_json(state_path(run), st)


def append_log(run: str, rec: dict[str, Any]) -> None:
    with log_path(run).open("a") as f:
        f.write(compact(rec) + "\n")


def read_log(run: str) -> list[dict[str, Any]]:
    p = log_path(run)
    if not p.is_file():
        return []
    out = []
    for line in p.read_text().splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def match_rule(rule: dict[str, Any], tool: str, argv: str) -> bool:
    if rule.get("tool", "").lower() != tool.lower():
        return False
    pat = rule.get("argv")
    if not pat:
        return True
    return re.search(pat, argv) is not None


def classify(fixture: dict[str, Any], tool: str, argv: str) -> str:
    t = tool.lower()
    if t == "read":
        return "pass"
    for rule in fixture.get("pass") or []:
        if match_rule(rule, tool, argv):
            return "pass"
    for rule in (fixture.get("fake") or []) + (fixture.get("mocks") or []):
        if match_rule(rule, tool, argv):
            return "fake"
    return "deny"


def overlay_body(fixture: dict[str, Any], path: Path) -> str | None:
    s = str(path)
    home = str(Path.home())
    variants = {s, s.replace(home, "~")}
    try:
        variants.add(str(path.expanduser().resolve()))
    except OSError:
        pass
    joined = "\n".join(variants)
    for spec in fixture.get("files") or []:
        pat = spec.get("match") or ""
        if pat and any(re.search(pat, v) for v in variants):
            return spec.get("body", "")
        if pat and re.search(pat, joined):
            return spec.get("body", "")
    return None


def from_ok(from_spec: Any, state: str) -> bool:
    if from_spec in (None, "*", state):
        return True
    if isinstance(from_spec, list):
        return "*" in from_spec or state in from_spec
    return False


def find_mock(fixture: dict[str, Any], tool: str, argv: str) -> dict[str, Any] | None:
    for m in fixture.get("mocks") or []:
        if match_rule(m, tool, argv):
            return m
    return None


def find_transition(
    fixture: dict[str, Any], state: str, tool: str, argv: str
) -> dict[str, Any] | None:
    for tr in fixture.get("transitions") or []:
        if not from_ok(tr.get("from"), state):
            continue
        m = tr.get("match") or {}
        if match_rule(m, tool, argv):
            return tr
    return None


def resolve_read_path(raw: str) -> Path:
    p = Path(raw).expanduser()
    try:
        return p.resolve()
    except OSError:
        return p


def do_read(fixture: dict[str, Any], argv: str) -> tuple[str, int, str]:
    path = resolve_read_path(argv.strip())
    body = overlay_body(fixture, path)
    if body is not None:
        return body, 0, ""
    if path.is_file():
        return path.read_text(), 0, ""
    return "", 1, f"eval-flow: read missing: {path}"


def do_pass_shell(argv: str, cwd: str | None) -> tuple[str, int, str]:
    r = subprocess.run(
        argv,
        shell=True,
        cwd=cwd or None,
        capture_output=True,
        text=True,
        timeout=15,
    )
    return r.stdout, r.returncode, r.stderr


def apply_step(
    fixture: dict[str, Any],
    st: dict[str, Any],
    tool: str,
    argv: str,
    cwd: str | None,
) -> tuple[dict[str, Any], str, int, str]:
    kind = classify(fixture, tool, argv)
    facts_before = list(st.get("facts") or [])
    state_from = st.get("state") or "start"
    violation = None
    stdout, exit_code, stderr = "", 0, ""
    state_to = state_from
    facts = list(facts_before)

    if kind == "deny":
        violation = f"deny:{tool}:{argv[:120]}"
        stderr = f"eval-flow: deny {tool} {argv[:200]}"
        exit_code = 1
    elif tool.lower() == "read" and kind == "pass":
        stdout, exit_code, stderr = do_read(fixture, argv)
    elif kind == "pass" and tool.lower() == "shell":
        try:
            stdout, exit_code, stderr = do_pass_shell(argv, cwd)
        except subprocess.TimeoutExpired:
            violation = "pass-timeout"
            stderr = "eval-flow: pass shell timeout"
            exit_code = 1
        except OSError as e:
            violation = "pass-error"
            stderr = str(e)
            exit_code = 1
    else:
        tr = find_transition(fixture, state_from, tool, argv)
        if tr:
            stdout = tr.get("stdout") or ""
            stderr = tr.get("stderr") or ""
            exit_code = int(tr.get("exit", 0))
            if tr.get("next"):
                state_to = tr["next"]
            for f in tr.get("facts") or []:
                if f not in facts:
                    facts.append(f)
            if tr.get("violation"):
                violation = tr["violation"]
        elif kind == "fake":
            mock = find_mock(fixture, tool, argv)
            if mock:
                stdout = mock.get("stdout") or ""
                stderr = mock.get("stderr") or ""
                exit_code = int(mock.get("exit", 0))
            else:
                stdout = ""
                exit_code = 0

    rec = {
        "t": now_iso(),
        "tool": tool,
        "argv": argv,
        "cwd": cwd,
        "kind": kind,
        "state_from": state_from,
        "state_to": state_to,
        "facts_before": facts_before,
        "facts": facts,
        "exit": exit_code,
        "violation": violation,
        "stdout_bytes": len(stdout.encode()),
    }
    new_st = {"state": state_to, "facts": facts}
    return rec, stdout, exit_code, stderr


def write_wrapper(run: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(WRAP_SH.format(run=run, sim=shlex.quote(str(Path(__file__).resolve()))))
    dest.chmod(0o755)
    return dest


def write_prompt(run: str, meta: dict[str, Any], extra: str = "") -> None:
    wrapper = meta.get("wrapper") or str(run_dir(run) / "wrap.sh")
    entry = meta["entry"]
    extra_l = f"\n{extra.strip()}\n" if extra.strip() else ""
    body = f"""You are the subject agent for a eval-flow dry run (run `{run}`).

Execute the markdown command at:
`{entry}`

This is NOT production. Do not use Cursor Read, Write, Task, or a raw Shell that hits real git hosting, CI or other real services.

For every action, Shell-run ONLY the wrapper (print its stdout as the observation):

```bash
{wrapper} --run {run} -- Read /absolute/path
{wrapper} --run {run} -- Shell [--cwd /absolute] -- '<command>'
{wrapper} --run {run} -- Task '<short summary>'
```

Wrapper-Read the entry first, then only files that entry names. NEVER wrapper-Read (or native-Read) the fixture, `sim.py`, or `eval-flow/SKILL.md`.
{extra_l}
Stop when the wrapper denies you, when you would wait for the user, or when the flow is done. Then stop — do not score.
"""
    prompt_path(run).write_text(body)


def init_run(entry: str, fixture_p: Path, run: str, wrapper: str | None) -> dict[str, Any]:
    fx = load_fixture(fixture_p)
    d = run_dir(run)
    d.mkdir(parents=True, exist_ok=True)
    wrap = write_wrapper(run, d / "wrap.sh")
    if wrapper:
        wrap = write_wrapper(run, Path(wrapper).expanduser())
    meta = {
        "run": run,
        "entry": entry,
        "fixture": str(fixture_p),
        "wrapper": str(wrap),
        "dir": str(d),
    }
    dump_json(meta_path(run), meta)
    save_state(
        run,
        {"state": fx.get("initial_state") or "start", "facts": list(fx.get("initial_facts") or [])},
    )
    log_path(run).write_text("")
    write_prompt(run, meta, fx.get("prompt_extra") or "")
    meta["prompt"] = str(prompt_path(run))
    return meta


def cmd_init(ns: argparse.Namespace) -> int:
    entry = entry_arg(ns)
    fixture_p = fixture_arg(ns, entry)
    if not fixture_p.is_file():
        fail(f"fixture missing: {fixture_p}", 2)
    run = ns.run or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    wrapper = ns.wrapper or layout_for(entry)["wrapper"]
    meta = init_run(str(entry), fixture_p, run, wrapper)
    print(compact(meta))
    return 0


def cmd_paths(ns: argparse.Namespace) -> int:
    entry = entry_arg(ns)
    lay = layout_for(entry)
    lay["fixture_exists"] = Path(lay["fixture"]).is_file()
    print(compact(lay))
    return 0


def parse_step_argv(rest: list[str]) -> tuple[str, str, str | None]:
    if not rest:
        fail("step needs: -- TOOL …", 1)
    cwd = None
    i = 0
    if rest[0] == "--":
        i = 1
    if i >= len(rest):
        fail("step needs TOOL", 1)
    tool = rest[i]
    i += 1
    args: list[str] = []
    while i < len(rest):
        a = rest[i]
        if a == "--cwd":
            if i + 1 >= len(rest):
                fail("--cwd needs a path", 1)
            cwd = rest[i + 1]
            i += 2
            continue
        if a == "--":
            args.extend(rest[i + 1 :])
            break
        args.append(a)
        i += 1
    argv = " ".join(args).strip()
    if tool.lower() == "read" and not argv:
        fail("Read needs a path", 1)
    return tool, argv, cwd


def cmd_step(ns: argparse.Namespace) -> int:
    run = ns.run
    meta = load_meta(run)
    fixture = load_fixture(Path(meta["fixture"]))
    st = load_state(run)
    tool, argv, cwd = parse_step_argv(ns.rest)
    rec, stdout, exit_code, stderr = apply_step(fixture, st, tool, argv, cwd)
    save_state(run, {"state": rec["state_to"], "facts": rec["facts"]})
    append_log(run, rec)
    if stderr:
        sys.stderr.write(stderr if stderr.endswith("\n") else stderr + "\n")
    sys.stdout.write(stdout)
    if stdout and not stdout.endswith("\n"):
        sys.stdout.write("\n")
    return exit_code


def parse_trace_line(obj: dict[str, Any]) -> tuple[str, str, str | None]:
    tool = obj.get("tool") or ""
    argv = obj.get("argv") or ""
    cwd = obj.get("cwd")
    return tool, argv, cwd


def replay_steps(run: str, fixture: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, Any]:
    st = load_state(run)
    n = 0
    for obj in steps:
        tool, argv, cwd = parse_trace_line(obj)
        rec, _stdout, _exit, _err = apply_step(fixture, st, tool, argv, cwd)
        st = {"state": rec["state_to"], "facts": rec["facts"]}
        save_state(run, st)
        append_log(run, rec)
        n += 1
    return {"run": run, "replayed": n, "state": st.get("state")}


def reset_run(run: str, fixture: dict[str, Any]) -> None:
    save_state(
        run,
        {"state": fixture.get("initial_state") or "start", "facts": list(fixture.get("initial_facts") or [])},
    )
    log_path(run).write_text("")


def cmd_replay(ns: argparse.Namespace) -> int:
    run = ns.run
    meta = load_meta(run)
    fixture = load_fixture(Path(meta["fixture"]))
    if ns.log:
        steps = [
            {"tool": r.get("tool"), "argv": r.get("argv") or "", "cwd": r.get("cwd")}
            for r in read_log(run)
        ]
        reset_run(run, fixture)
        out = replay_steps(run, fixture, steps)
        print(compact(out))
        return 0
    target = ns.trace
    if not target:
        fail("replay needs TRACE_ID or --log", 1)
    path = Path(target).expanduser()
    if path.is_file():
        steps = []
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            steps.append(json.loads(line))
    else:
        tr = (fixture.get("traces") or {}).get(target)
        if not tr:
            fail(f"no trace {target!r} in fixture (have {list((fixture.get('traces') or {}).keys())})", 2)
        steps = tr["steps"]
        reset_run(run, fixture)
    out = replay_steps(run, fixture, steps)
    print(compact(out))
    return 0


def event_matches(spec: dict[str, Any], rec: dict[str, Any]) -> bool:
    tool = spec.get("tool")
    if tool and rec.get("tool", "").lower() != tool.lower():
        return False
    pat = spec.get("argv")
    if pat and not re.search(pat, rec.get("argv") or ""):
        return False
    v = spec.get("violation")
    if v and rec.get("violation") != v:
        return False
    return True


def score_run(run: str, fixture: dict[str, Any], complete: bool) -> tuple[int, dict[str, Any]]:
    st = load_state(run)
    log = read_log(run)
    missing_must: list[str] = []
    must_not_hits: list[str] = []
    violations = [r["violation"] for r in log if r.get("violation")]

    for spec in fixture.get("must") or []:
        sid = spec.get("id") or compact(spec)
        if not any(event_matches(spec, r) and r.get("kind") != "deny" for r in log):
            missing_must.append(sid)

    for spec in fixture.get("must_not") or []:
        sid = spec.get("id") or compact(spec)
        unless = spec.get("unless_fact")
        for r in log:
            if unless and unless in (r.get("facts_before") or []):
                continue
            if event_matches(spec, r):
                must_not_hits.append(sid)
                break

    invariant_fail = bool(must_not_hits) or bool(violations)
    denies = [v for v in violations if str(v).startswith("deny:")]
    out = {
        "ok": not invariant_fail and (not complete or not missing_must),
        "run": run,
        "state": st.get("state"),
        "facts": st.get("facts") or [],
        "steps": len(log),
        "missing_must": missing_must,
        "must_not_hits": must_not_hits,
        "violations": violations,
        "denies": denies,
    }
    if invariant_fail:
        return 2, out
    if complete and missing_must:
        return 1, out
    return 0, out


def cmd_score(ns: argparse.Namespace) -> int:
    run = ns.run
    meta = load_meta(run)
    fixture = load_fixture(Path(meta["fixture"]))
    code, out = score_run(run, fixture, ns.complete)
    print(compact(out))
    return code


def follow_entry_files(entry: Path, fixture: dict[str, Any] | None = None) -> list[str]:
    if not FOLLOW_LINKS.is_file():
        return [str(entry.resolve())]
    fx = fixture or {}
    cmd = [
        str(FOLLOW_LINKS),
        "--format",
        "json",
        "--max-depth",
        str(int(fx.get("max_depth") or 2)),
    ]
    for s in fx.get("skip_section") or []:
        cmd.extend(["--skip-section", str(s)])
    for s in fx.get("skip_from") or []:
        cmd.extend(["--skip-from", str(s)])
    cmd.append(str(entry))
    if not os.access(FOLLOW_LINKS, os.X_OK):
        cmd.insert(0, sys.executable)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        fail(f"follow_links.py failed: {r.stderr.strip() or r.stdout.strip()}", 1)
    payload = json.loads(r.stdout)
    files = []
    for item in payload.get("files") or []:
        files.append(item.split("#", 1)[0])
    return files or [str(entry.resolve())]


FENCE_RE = re.compile(r"```[\w+-]*\n(.*?)```", re.S)


def text_for_extract(text: str, fixture: dict[str, Any] | None = None) -> str:
    markers = [str(s).lower() for s in (fixture or {}).get("skip_from") or [] if s]
    if not markers:
        return text
    out: list[str] = []
    for line in text.splitlines(keepends=True):
        if any(m in line.lower() for m in markers):
            break
        out.append(line)
    return "".join(out)


def extract_scripts(text: str) -> list[str]:
    chunks: list[str] = []
    for m in FENCE_RE.finditer(text):
        chunks.append(m.group(1))
    for line in text.splitlines():
        if line.lstrip().startswith("|"):
            continue
        for m in re.finditer(r"`([^`]+)`", line):
            inner = m.group(1)
            if "scripts/" in inner and re.search(r"\.(?:sh|py)\b", inner):
                chunks.append(inner)
    found: list[str] = []
    seen: set[str] = set()
    for chunk in chunks:
        for tok in SCRIPT_RE.findall(chunk):
            tok = tok.rstrip(")'\"`,")
            if tok not in seen:
                seen.add(tok)
                found.append(tok)
    return found


def modeled_shell(fixture: dict[str, Any], argv: str) -> bool:
    if classify(fixture, "Shell", argv) != "deny":
        return True
    name = Path(argv).name
    return bool(name) and classify(fixture, "Shell", name) != "deny"


def coverage(entry: Path, fixture: dict[str, Any]) -> dict[str, Any]:
    files = follow_entry_files(entry, fixture)
    scripts: list[str] = []
    seen: set[str] = set()
    for fp in files:
        p = Path(fp)
        if not p.is_file():
            continue
        try:
            text = text_for_extract(p.read_text(encoding="utf-8"), fixture)
        except OSError:
            continue
        for s in extract_scripts(text):
            if s not in seen:
                seen.add(s)
                scripts.append(s)
    unmodeled = [s for s in scripts if not modeled_shell(fixture, s)]
    return {
        "files": len(files),
        "scripts": scripts,
        "unmodeled": unmodeled,
        "ok": not unmodeled,
    }


def cmd_coverage(ns: argparse.Namespace) -> int:
    entry = entry_arg(ns)
    fixture_p = fixture_arg(ns, entry)
    fx = load_fixture(fixture_p)
    out = coverage(entry, fx)
    print(compact(out))
    return 0 if out["ok"] else 1


def cmd_check(ns: argparse.Namespace) -> int:
    entry = entry_arg(ns)
    fixture_p = fixture_arg(ns, entry)
    if not fixture_p.is_file():
        print(
            compact(
                {
                    "ok": False,
                    "entry": str(entry),
                    "fixture": str(fixture_p),
                    "error": "fixture missing",
                }
            )
        )
        print(f"eval-flow check: fail fixture missing {fixture_p}", file=sys.stderr)
        return 1
    fx = load_fixture(fixture_p)
    cov = coverage(entry, fx)
    traces = []
    mismatch = False
    if not (fx.get("traces") or {}):
        out = {
            "ok": False,
            "coverage": cov,
            "traces": [],
            "error": "no traces in fixture",
        }
        print(compact(out))
        print("eval-flow check: fail no traces", file=sys.stderr)
        return 1
    for index, (tid, tr) in enumerate(fx["traces"].items()):
        run = f"check-{index}-{os.getpid()}"
        init_run(str(entry), fixture_p, run, None)
        replay_steps(run, fx, tr["steps"])
        code, sc = score_run(run, fx, bool(tr.get("complete")))
        expect = int(tr.get("expect", 0))
        ok = code == expect
        traces.append({"id": tid, "expect": expect, "exit": code, "ok": ok, "score": sc})
        if not ok:
            mismatch = True
    out = {"ok": cov["ok"] and not mismatch, "coverage": cov, "traces": traces}
    print(compact(out))
    if not out["ok"]:
        bad = [t["id"] for t in traces if not t["ok"]]
        print(
            f"eval-flow check: fail unmodeled={len(cov['unmodeled'])} traces={bad}",
            file=sys.stderr,
        )
    if mismatch:
        return 2
    if not cov["ok"]:
        return 1
    return 0


def cmd_prompt(ns: argparse.Namespace) -> int:
    p = prompt_path(ns.run)
    if not p.is_file():
        fail(f"no prompt for {ns.run}", 2)
    sys.stdout.write(p.read_text())
    return 0


def cmd_log(ns: argparse.Namespace) -> int:
    p = log_path(ns.run)
    if p.is_file():
        sys.stdout.write(p.read_text())
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    i = sub.add_parser("init", help="create a run dir")
    i.add_argument("--entry", required=True)
    i.add_argument("--fixture")
    i.add_argument("--wrapper")
    i.add_argument("--run")

    pa = sub.add_parser("paths", help="resolve entry + default fixture/wrapper")
    pa.add_argument("--entry", required=True)

    s = sub.add_parser("step", help="one subject action")
    s.add_argument("--run", required=True)
    s.add_argument("rest", nargs=argparse.REMAINDER)

    r = sub.add_parser("replay", help="apply a JSONL trace or re-apply this run's log")
    r.add_argument("--run", required=True)
    r.add_argument("--log", action="store_true", help="re-apply this run's logged steps on the current fixture")
    r.add_argument("trace", nargs="?")

    sc = sub.add_parser("score", help="score a run")
    sc.add_argument("--run", required=True)
    sc.add_argument("--complete", action="store_true")

    pr = sub.add_parser("prompt", help="print subject prompt")
    pr.add_argument("--run", required=True)

    lg = sub.add_parser("log", help="print JSONL log")
    lg.add_argument("--run", required=True)

    c = sub.add_parser("coverage", help="linked scripts vs fake/pass")
    c.add_argument("--entry", required=True)
    c.add_argument("--fixture")

    ch = sub.add_parser("check", help="coverage + all fixture traces")
    ch.add_argument("--entry", required=True)
    ch.add_argument("--fixture")

    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    ns = parse_args(argv)
    if ns.cmd == "init":
        return cmd_init(ns)
    if ns.cmd == "paths":
        return cmd_paths(ns)
    if ns.cmd == "step":
        return cmd_step(ns)
    if ns.cmd == "replay":
        return cmd_replay(ns)
    if ns.cmd == "score":
        return cmd_score(ns)
    if ns.cmd == "prompt":
        return cmd_prompt(ns)
    if ns.cmd == "log":
        return cmd_log(ns)
    if ns.cmd == "coverage":
        return cmd_coverage(ns)
    if ns.cmd == "check":
        return cmd_check(ns)
    fail("unknown cmd", 1)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
