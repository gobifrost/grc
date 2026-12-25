import ast
from pathlib import Path

import yaml


ROOT = Path(__file__).parents[1]


def _manifest(name: str) -> dict:
    return yaml.safe_load((ROOT / ".bifrost" / name).read_text())


def _table_by_name(name: str) -> dict:
    tables = _manifest("tables.yaml")["tables"].values()
    return next(table for table in tables if table["name"] == name)


def _agent_by_name(name: str) -> dict:
    agents = _manifest("agents.yaml")["agents"].values()
    return next(agent for agent in agents if agent["name"] == name)


def test_ig1_schema_and_agent_tools_are_registered_with_least_privilege():
    framework_columns = {
        column["name"]: column
        for column in _table_by_name("grc-frameworks")["schema"]["columns"]
    }
    override_columns = {
        column["name"]: column
        for column in _table_by_name("grc-assessment-control-overrides")["schema"]["columns"]
    }
    assert framework_columns["ig1_profile"]["type"] == "string"
    assert override_columns["ig1_maturity"]["type"] == "number"

    workflows = _manifest("workflows.yaml")["workflows"]
    registered = {
        workflow["function_name"]: workflow
        for workflow in workflows.values()
        if workflow.get("function_name") in {
            "grc_v2_get_ig1_scores",
            "grc_v2_set_ig1_profile",
            "grc_v2_set_ig1_maturity",
        }
    }
    assert set(registered) == {
        "grc_v2_get_ig1_scores",
        "grc_v2_set_ig1_profile",
        "grc_v2_set_ig1_maturity",
    }

    source_path = ROOT / "workflows/grc_v2/grc_ig1.py"
    functions = {
        node.name
        for node in ast.parse(source_path.read_text()).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert set(registered) <= functions

    reader_roles = {"GRC Auditor", "GRC Administrator", "GRC Contributor"}
    writer_roles = {"GRC Administrator", "GRC Contributor"}
    read_tool = registered["grc_v2_get_ig1_scores"]
    assert read_tool["path"] == "workflows/grc_v2/grc_ig1.py"
    assert read_tool["type"] == "tool"
    assert set(read_tool["role_names"]) == reader_roles
    for name in ("grc_v2_set_ig1_profile", "grc_v2_set_ig1_maturity"):
        tool = registered[name]
        assert tool["path"] == "workflows/grc_v2/grc_ig1.py"
        assert tool["type"] == "tool"
        assert set(tool["role_names"]) == writer_roles

    investigator = _agent_by_name("GRC Investigation Agent")
    steward = _agent_by_name("GRC Steward")
    assert read_tool["id"] in investigator["tool_ids"]
    assert read_tool["id"] in steward["tool_ids"]
    assert registered["grc_v2_set_ig1_profile"]["id"] not in investigator["tool_ids"]
    assert registered["grc_v2_set_ig1_maturity"]["id"] not in investigator["tool_ids"]
    assert registered["grc_v2_set_ig1_profile"]["id"] in steward["tool_ids"]
    assert registered["grc_v2_set_ig1_maturity"]["id"] in steward["tool_ids"]
