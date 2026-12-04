import pytest
from conftest import client

from ctower.agents import ContractAgent, CostAgent, RiskAgent, ScheduleAgent
from ctower.scenario import build_scenario
from ctower.tools import ToolClient, build_servers


def test_tool_discovery(servers):
    tools = {spec.name for s in servers for spec in s.list_tools()}
    assert (
        len(tools) == 11
        and {"schedule.status", "cost.evm_summary", "contracts.claims", "risk.mitigations"} <= tools
    )
    spec = next(
        s for srv in servers for s in srv.list_tools() if s.name == "contracts.aged_change_orders"
    )
    assert spec.input_schema["properties"]["min_age_days"]["type"] == "integer"


def test_argument_validation_returns_errors_not_exceptions(servers):
    contracts = servers[2]
    assert contracts.call_tool("contracts.aged_change_orders", {"min_age_days": "x"})["isError"]
    assert contracts.call_tool("contracts.aged_change_orders", {"min_age_days": True})["isError"]
    assert contracts.call_tool("contracts.aged_change_orders", {"bogus": 1})["isError"]
    assert contracts.call_tool("nope")["isError"]
    assert not contracts.call_tool("contracts.aged_change_orders")["isError"]  # default applies


def test_tool_outputs_match_the_scenario(servers):
    state = servers[0].state
    cost = servers[1].call_tool("cost.evm_summary")["content"]
    ev, ac = (sum(x[k] for x in state["cost_lines"]) for k in ("ev", "ac"))
    assert cost["cpi"] == pytest.approx(ev / ac, abs=0.001) and cost["eac"] == pytest.approx(
        500 / (ev / ac), abs=0.1
    )
    assert servers[2].call_tool("contracts.open_exposure")["content"][
        "total_musd"
    ] == pytest.approx(18.2)
    assert servers[0].call_tool("schedule.forecast_finish")["content"][
        "slip_days"
    ] == pytest.approx(36.0)


def test_allow_list_denies_and_audits(servers, audit):
    c = client(servers, audit, {"schedule.status"}, "schedule_agent")
    assert c.call("schedule.status")["spi"] < 1
    with pytest.raises(PermissionError):
        c.call("cost.evm_summary")
    assert [e["event"] for e in audit.entries] == ["tool_call", "tool_denied"]


def test_invalid_call_is_audited_and_raises(servers, audit):
    c = client(servers, audit, {"risk.top"})
    with pytest.raises(ValueError):
        c.call("risk.top", n="three")
    assert audit.entries[-1]["data"]["error"] is True


def test_healthy_project_raises_no_findings():
    servers, audit = (
        build_servers(build_scenario("healthy")),
        __import__("ctower.audit", fromlist=["AuditLog"]).AuditLog(),
    )
    for agent in (ScheduleAgent(), CostAgent(), ContractAgent(), RiskAgent()):
        f, r = agent.run(ToolClient(servers, agent.allowed, agent.name, audit))
        assert f == [] and r == []


def test_each_agent_finds_its_planted_problem(servers, audit):
    out = {}
    for agent in (ScheduleAgent(), CostAgent(), ContractAgent(), RiskAgent()):
        out[agent.name] = agent.run(ToolClient(servers, agent.allowed, agent.name, audit))
    assert (
        out["schedule_agent"][0][0].severity == "warning"
        and "36 days" in out["schedule_agent"][0][0].detail
    )
    assert out["cost_agent"][0][0].severity == "critical" and len(out["cost_agent"][1]) == 2
    assert {f.title for f in out["contract_agent"][0]} == {
        "Commercial exposure is building",
        "A claim alleges Owner-caused delay",
    }
    assert out["risk_agent"][0][0].severity == "critical"
    assert all(
        f.evidence and all("tool" in e for e in f.evidence) for fs, _ in out.values() for f in fs
    )
