#!/usr/bin/env python3
"""Measure which subagent or skill Claude Code routes a request to.

With many skills and custom subagents installed, the question is not only
"does my agent work?" but "does Claude pick it, and does a competing skill
steal the request?". This runner answers that with real runs.

How it measures, and why it is cheap:
    It runs `claude -p <query> --output-format stream-json --verbose` and reads
    the stream live. A routing decision shows up as a tool_use block:

        {"type": "tool_use", "name": "Skill", "input": {"skill": "..."}}
        {"type": "tool_use", "name": "Agent", "input": {"subagent_type": "..."}}

    Reading that block is an objective check, so no LLM judge is needed. The
    run is killed as soon as the first decision appears; everything after it
    adds nothing to the measurement.

What not to do (learned the hard way):
    Do not block the working tools with --disallowedTools to save money. With a
    crippled environment the model sees that a delegate could not do anything
    and answers in text instead of delegating, so you measure something else.

Usage:
    python route_evals.py --dry-run
    python route_evals.py --project demo --repeats 4 --model sonnet
    python route_evals.py --filter sql --env MY_HOOKS_QUIET=1

Every run is a real model call. Use --dry-run first.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def find_claude() -> str:
    for name in ("claude", "claude.cmd", "claude.exe"):
        path = shutil.which(name)
        if path:
            return path
    sys.exit("Claude Code executable not found on PATH.")


def load_cases(folder: Path, text_filter: str | None = None) -> list[dict]:
    cases = []
    for f in sorted(folder.rglob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            print(f"  WARNING: {f.name} is not valid JSON ({e}); skipped.")
            continue
        data.setdefault("id", f.stem)
        if text_filter and text_filter not in data["id"]:
            continue
        cases.append(data)
    return cases


def _blocks(line: str) -> list[dict]:
    line = line.strip()
    if not line.startswith("{"):
        return []
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return []  # the CLI interleaves system events whose shape changes between versions
    message = event.get("message")
    if not isinstance(message, dict) or not isinstance(message.get("content"), list):
        return []
    return [b for b in message["content"] if isinstance(b, dict)]


def route_of_line(line: str) -> str | None:
    """Return 'skill:<name>' or 'agent:<name>' if this stream-json line holds a routing decision."""
    for block in _blocks(line):
        if block.get("type") != "tool_use":
            continue
        name = block.get("name")
        inp = block.get("input") or {}
        if name == "Skill":
            return "skill:" + str(inp.get("skill", "?"))
        if name in ("Task", "Agent"):  # the delegation tool has had both names
            return "agent:" + str(inp.get("subagent_type") or inp.get("agent_type") or "?")
    return None


def trace_of_line(line: str) -> tuple[list[str], str | None]:
    """Tools used and last text, to diagnose a 'routed to nothing' without paying for the run again."""
    tools, text = [], None
    for block in _blocks(line):
        if block.get("type") == "tool_use" and block.get("name"):
            tools.append(block["name"])
        elif block.get("type") == "text" and block.get("text", "").strip():
            text = block["text"].strip()
    return tools, text


def judge(case: dict, seen: list[str]) -> tuple[str, str]:
    expect = case.get("expect")
    forbid = case.get("forbid") or []
    hit = [r for r in forbid if r in seen]
    if hit:
        return "FAIL", "also took " + ", ".join(hit)
    if expect is None:
        if seen:
            return "FAIL", "should answer directly, took " + ", ".join(seen)
        return "PASS", "answered directly"
    if expect in seen:
        return "PASS", "took " + expect
    if seen:
        return "FAIL", f"expected {expect}, took " + ", ".join(seen)
    return "FAIL", f"expected {expect}, routed to nothing"


def run_case(claude: str, case: dict, project: Path | None, model: str | None,
             extra_env: dict, timeout_s: int) -> dict:
    query = (case.get("query") or "").strip()
    start = time.monotonic()
    seen: list[str] = []
    tools: list[str] = []
    last_text = None
    expired = False

    with tempfile.TemporaryDirectory(prefix="route-eval-") as tmp:
        cwd = str(project) if project else tmp
        cmd = [claude, "-p", query, "--output-format", "stream-json", "--verbose", "--strict-mcp-config"]
        if model:
            cmd += ["--model", model]
        proc = subprocess.Popen(
            cmd, cwd=cwd, env={**os.environ, **extra_env},
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )

        def kill():
            nonlocal expired
            expired = True
            proc.kill()

        timer = threading.Timer(timeout_s, kill)
        timer.start()
        try:
            for line in proc.stdout:
                route = route_of_line(line)
                if route:
                    seen.append(route)
                    break  # first decision is what we measure; stop paying
                ts, txt = trace_of_line(line)
                tools += [t for t in ts if t not in tools]
                last_text = txt or last_text
        finally:
            timer.cancel()
            proc.kill()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass

    seconds = round(time.monotonic() - start, 1)
    if expired and not seen:
        verdict, reason = "TIMEOUT", f"no decision in {timeout_s} s"
    else:
        verdict, reason = judge(case, seen)
    return {"verdict": verdict, "reason": reason, "routes": seen, "seconds": seconds,
            "tools_before": tools, "last_text": (last_text or "")[:400]}


def main() -> int:
    ap = argparse.ArgumentParser(description="Measure Claude Code routing to subagents and skills.")
    ap.add_argument("--cases", default=str(ROOT / "cases"), help="folder with case JSON files")
    ap.add_argument("--project", help="run inside this project folder (its .claude/agents load); default: an empty temp folder")
    ap.add_argument("--filter", help="only cases whose id contains this text")
    ap.add_argument("--repeats", type=int, default=4, help="runs per case; routing is not deterministic (default 4)")
    ap.add_argument("--model", help="model passed to claude --model")
    ap.add_argument("--timeout", type=int, default=240, help="seconds per run")
    ap.add_argument("--env", action="append", default=[], metavar="KEY=VALUE", help="extra environment for the runs")
    ap.add_argument("--out", default=str(ROOT / "results"), help="folder for the JSON results")
    ap.add_argument("--dry-run", action="store_true", help="list what would run, spend nothing")
    args = ap.parse_args()

    cases = load_cases(Path(args.cases), args.filter)
    if not cases:
        sys.exit("No cases to run.")
    if args.dry_run:
        print(f"{len(cases)} cases x {args.repeats} repeats would run:")
        for c in cases:
            print(f"  {c['id']}: expect {c.get('expect') or '(direct answer)'}"
                  + (f", forbid {', '.join(c['forbid'])}" if c.get("forbid") else ""))
        return 0

    extra_env = dict(kv.split("=", 1) for kv in args.env)
    project = Path(args.project).resolve() if args.project else None
    claude = find_claude()
    width = max(len(c["id"]) for c in cases)
    results = []
    for i, case in enumerate(cases, 1):
        print(f"[{i}/{len(cases)}] {case['id']:<{width}} ", end="", flush=True)
        attempts = [run_case(claude, case, project, args.model, extra_env, args.timeout) for _ in range(args.repeats)]
        ok = sum(a["verdict"] == "PASS" for a in attempts)
        reasons = sorted({a["reason"] for a in attempts if a["verdict"] != "PASS"})
        print(f"{ok}/{args.repeats}  " + ("; ".join(reasons) if reasons else "always right"))
        results.append({"id": case["id"], "query": case.get("query"), "expect": case.get("expect"),
                        "forbid": case.get("forbid") or [], "passes": ok, "repeats": args.repeats,
                        "attempts": attempts})

    all_ok = sum(r["passes"] == r["repeats"] for r in results)
    runs = sum(r["repeats"] for r in results)
    hits = sum(r["passes"] for r in results)
    print(f"\nCases right in every repeat: {all_ok}/{len(results)}")
    print(f"Right over all runs: {hits}/{runs} ({100 * hits / runs:.0f} %)")
    out = Path(args.out)
    out.mkdir(exist_ok=True)
    dest = out / (time.strftime("%Y-%m-%d-%H%M") + ".json")
    dest.write_text(json.dumps({"date": time.strftime("%Y-%m-%d %H:%M"), "model": args.model,
                                "project": args.project, "cases": len(results), "repeats": args.repeats,
                                "all_repeats_right": all_ok, "runs": runs, "hits": hits,
                                "results": results}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved: {dest}")
    return 0 if all_ok == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
