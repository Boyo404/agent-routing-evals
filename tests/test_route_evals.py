import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from route_evals import judge, load_cases, route_of_line, trace_of_line  # noqa: E402


def line(*blocks):
    return json.dumps({"type": "assistant", "message": {"content": list(blocks)}})


class ParseTests(unittest.TestCase):
    def test_skill(self):
        self.assertEqual(route_of_line(line({"type": "tool_use", "name": "Skill", "input": {"skill": "pdf"}})), "skill:pdf")

    def test_agent_both_tool_names_and_fields(self):
        for name in ("Agent", "Task"):
            for field in ("subagent_type", "agent_type"):
                l = line({"type": "tool_use", "name": name, "input": {field: "sql-query-reviewer"}})
                self.assertEqual(route_of_line(l), "agent:sql-query-reviewer")

    def test_other_tools_are_not_routes(self):
        self.assertIsNone(route_of_line(line({"type": "tool_use", "name": "Read", "input": {"file_path": "x"}})))

    def test_garbage_lines(self):
        for l in ["", "not json", "{broken", json.dumps({"type": "system", "subtype": "init"})]:
            self.assertIsNone(route_of_line(l))

    def test_trace(self):
        tools, text = trace_of_line(line({"type": "tool_use", "name": "Read", "input": {}}, {"type": "text", "text": " hi "}))
        self.assertEqual((tools, text), (["Read"], "hi"))


class JudgeTests(unittest.TestCase):
    def test_pass_fail(self):
        self.assertEqual(judge({"expect": "agent:a"}, ["agent:a"])[0], "PASS")
        self.assertEqual(judge({"expect": "agent:a"}, ["skill:b"])[0], "FAIL")
        self.assertEqual(judge({"expect": "agent:a"}, [])[1], "expected agent:a, routed to nothing")

    def test_negative_and_forbid(self):
        self.assertEqual(judge({"expect": None}, [])[0], "PASS")
        self.assertEqual(judge({"expect": None}, ["agent:a"])[0], "FAIL")
        self.assertEqual(judge({"expect": None, "forbid": ["agent:a"]}, ["agent:a"])[1], "also took agent:a")


class CaseFileTests(unittest.TestCase):
    def test_shipped_cases_are_valid(self):
        here = os.path.join(os.path.dirname(__file__), "..")
        from pathlib import Path
        cases = load_cases(Path(here) / "cases")
        self.assertEqual(len(cases), 8)
        agents = {p[:-3] for p in os.listdir(os.path.join(here, "demo", ".claude", "agents"))}
        for c in cases:
            self.assertIn("query", c)
            if c["expect"]:
                self.assertIn(c["expect"].split(":", 1)[1], agents, c["id"])


if __name__ == "__main__":
    unittest.main()
