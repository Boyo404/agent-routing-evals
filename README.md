# agent-routing-evals

Measures **which subagent or skill Claude Code picks** for a request, with real runs and no LLM judge.

## Why

Once you have a dozen custom subagents and a hundred installed skills, they compete. A generic third-party skill can quietly steal requests that one of your own agents should handle, and you only notice when the output comes back wrong. This runner turns "does Claude route this to the right place?" into a number you can track after every change to an agent's description.

## How it works

For each case it runs `claude -p "<query>" --output-format stream-json --verbose` and reads the stream live. A routing decision appears as a `tool_use` block, `Skill` with a skill name or `Agent`/`Task` with a `subagent_type`. The first such block is the verdict, and the run is killed right there. That makes it cheap: you pay for the decision, not for the work.

Each case is a small JSON file:

```json
{"id": "sql-01-review", "query": "Review this query for performance problems...", "expect": "agent:sql-query-reviewer", "forbid": []}
```

- `expect` can be `agent:<name>`, `skill:<name>`, or `null` (Claude should answer directly).
- `forbid` lists routes that count as a failure. Because the run stops at the first decision, a forbidden route only counts when it is that first decision (see Limits).

Routing is not deterministic, so every case runs several times (`--repeats`, default 4). A case that is right 2 times out of 4 tells you something different from 0 out of 4.

## What the private suite taught

- **Don't save money by disabling tools.** With `--disallowedTools` cutting the working tools, the model sees that a delegate could not do anything and answers in text instead of delegating. You end up measuring a different thing. The cost is controlled by stopping at the first decision instead.
- **A failure is usually in the `description`, not the agent body.** The description is the only text Claude reads when deciding where to route. When a third-party skill steals a request, narrowing or removing the skill works better than widening your agent, because a wider description causes the next collision.
- **Keep the run trace.** For runs that route nowhere, the runner saves which tools the model used and its last text. More than once a "routing failure" turned out to be a network error or a model asking a clarifying question, which is a problem with the test case, not with routing.

## Results

**Demo in this repo** (`demo/.claude/agents`, three sample agents, eight cases): measured 2026-11-26 with `--model sonnet`, 4 repeats. With descriptions saying "Use PROACTIVELY": 14/32 runs right, 2/8 cases right in every repeat. All 18 failures were the main model answering a small, self-contained task inline. Rewritten to "MUST BE USED ... Delegate instead of answering inline", the run was cut short by my account's usage limit after 17 of 32 runs. All 17 runs that reached the model were right (changelog 8/8, up from 2/8; negatives 8/8; regex 1/1). The other 15 returned the usage-limit message, so SQL and most of regex were not measured in the second run. The raw file scores that run 17/32; only the saved `last_text` of each run shows why, which is the reason the runner keeps it. Raw results are in `measurements/`.

**My private suite** (33 cases, run against a setup with 32 agents in October 2026 plus installed skills, not published because the cases name clients and private projects): 31 of 33 cases right in all 3 repeats, 93 of 99 runs, on 2026-10-26.

## Requirements

- Python, standard library only. The GitHub Actions workflow tests Python 3.9 and 3.12 on Linux and Windows.
- For real runs, Claude Code with `claude` on your PATH. The runner looks for `claude`, `claude.cmd` or `claude.exe`, and every run is a model call on the account Claude Code uses.
- The unit tests and `--dry-run` do not need Claude Code.

## Run it

```
python route_evals.py --dry-run
python route_evals.py --project demo --repeats 4 --model sonnet
python -m unittest discover -s tests
```

- `--project` runs Claude inside that folder, so its `.claude/agents` and `CLAUDE.md` load. Without it, each run uses an empty temp folder.
- User-level agents and skills (`~/.claude`) always load, and they are part of what competes.
- `--env KEY=VALUE` passes variables to the runs, for example to silence your own hooks while measuring.
- MCP servers are turned off with `--strict-mcp-config`: they are slow to start and not part of the routing decision. That is a known limit of the measurement.

Every run is a real model call. Use `--dry-run` first.

## Limits

- It measures the **first** decision only. If a forbidden route comes after the expected one, the case still passes.
- Results depend on everything installed on the machine that runs it. The demo numbers come from a machine with many user-level agents and skills, so they are not a clean-room number.
- Eight demo cases are a smoke test, not a benchmark.
- The runner does not tell an error response from a direct answer: a usage-limit or network error scores FAIL on a case that expects a route and PASS on a case that expects none. Read `last_text` before trusting a score.

## How this was built

The method comes from the evaluation suite I designed and built with Claude Code for my own agents. I rewrote this public version in English and generalized it with Claude Code. My review agents check each change first, then I review it myself before it ships. Every number above comes from a real run.

## Help

Questions and bug reports: open an issue at https://github.com/Boyo404/agent-routing-evals/issues.

## License

MIT
