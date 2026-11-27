# agent-routing-evals

Measures **which subagent or skill Claude Code picks** for a request, with real runs and no LLM judge.

Once you have a dozen custom subagents and a hundred installed skills, they compete. A generic third-party skill can quietly steal requests that one of your own agents should handle, and you only notice when the output comes back wrong. This runner turns "does Claude route this to the right place?" into a number you can track after every change to an agent's description.

## How it works

For each case it runs `claude -p "<query>" --output-format stream-json --verbose` and reads the stream live. A routing decision appears as a `tool_use` block, `Skill` with a skill name or `Agent`/`Task` with a `subagent_type`. The first such block is the verdict, and the run is killed right there. That makes it cheap: you pay for the decision, not for the work.

Each case is a small JSON file:

```json
{"id": "sql-01-review", "query": "Review this query for performance problems...", "expect": "agent:sql-query-reviewer", "forbid": []}
```

- `expect` can be `agent:<name>`, `skill:<name>`, or `null` (Claude should answer directly).
- `forbid` lists routes that count as a failure even if the expected one also appears.

Routing is not deterministic, so every case runs several times (`--repeats`, default 4). A case that is right 2 times out of 4 tells you something different from 0 out of 4.

## What the private suite taught

- **Don't save money by disabling tools.** With `--disallowedTools` cutting the working tools, the model sees that a delegate could not do anything and answers in text instead of delegating. You end up measuring a different thing. The cost is controlled by stopping at the first decision instead.
- **A failure is usually in the `description`, not the agent body.** The description is the only text Claude reads when deciding where to route. When a third-party skill steals a request, narrowing or removing the skill works better than widening your agent, because a wider description causes the next collision.
- **Keep the run trace.** For runs that route nowhere, the runner saves which tools the model used and its last text. More than once a "routing failure" turned out to be a network error or a model asking a clarifying question, which is a problem with the test case, not with routing.

## Results

**Demo in this repo** (`demo/.claude/agents`, three sample agents, eight cases): measured 2026-11-26 with `--model sonnet`, 4 repeats. With descriptions saying "Use PROACTIVELY": 14/32 runs right, 2/8 cases right in every repeat. Rewritten to "MUST BE USED ... Delegate instead of answering inline": 17/32, 4/8. The changelog agent went from 2/8 runs to 8/8; SQL went from 4/8 to 0/8; regex stayed near zero. Every failure was the main model answering a small, self-contained task inline. Stronger wording is not a reliable fix, which is exactly why routing needs measuring. Raw results are in `measurements/`.

**My private suite** (33 cases over the 32 agents I had in October 2026 plus my installed skills, not published because the cases name clients and private projects): 31 of 33 cases right in all 3 repeats, 93 of 99 runs, on 2026-10-26.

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

## How this was built

The method comes from the evaluation suite I designed and directed with Claude Code for my own agents. This public version was rewritten in English and generalized with Claude Code at my direction. Every number above comes from a real run.

## License

MIT
