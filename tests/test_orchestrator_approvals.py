import pytest

from ctower.agents import Agent, Recommendation
from ctower.approvals import ApprovalPolicy, ApprovalQueue, NotAuthorized
from ctower.audit import AuditLog
from ctower.orchestrator import AllAgents, Orchestrator


def test_triage_wakes_no_agents_for_a_healthy_project():
    r = Orchestrator("healthy").run()
    assert r.planned == [] and r.findings == [] and r.recommendations == [] and r.tool_calls == 5


def test_triage_wakes_only_the_relevant_agents():
    assert Orchestrator("claims").run().planned == ["contract_agent", "risk_agent"]
    assert Orchestrator("delay").run().planned[0] == "schedule_agent"


def test_crisis_findings_ranking_and_ids(crisis):
    assert [f.id for f in crisis.findings] == ["F-01", "F-02", "F-03", "F-04", "F-05"]
    prios = [r.priority for r in crisis.recommendations]
    assert (
        prios == sorted(prios, reverse=True) and [r.id for r in crisis.recommendations][0] == "R-01"
    )
    assert crisis.tool_calls > 10


def test_conflict_between_acceleration_and_cost_is_flagged(crisis):
    accel = next(r for r in crisis.recommendations if r.kind == "schedule")
    assert "Conditional" in accel.note


def test_budget_headroom_defers_lower_priority_actions():
    orch = Orchestrator("crisis")
    orch.state["project"]["contingency_drawn"] = 39.0  # only 1 MUSD of headroom left
    r = orch.run()
    assert any(x.status == "deferred" for x in r.recommendations)
    assert sum(x.cost_musd for x in r.recommendations if x.status != "deferred") <= 1.0
    assert all(x.id not in r.queue.items for x in r.recommendations if x.status == "deferred")


def test_failing_agent_is_isolated():
    class Broken(Agent):
        name, allowed = "broken_agent", set()

        def run(self, tools):
            raise RuntimeError("model timeout")

    from ctower.agents import DEFAULT_AGENTS

    orch = Orchestrator(
        "crisis", agents=[Broken()] + [a() for a in DEFAULT_AGENTS], planner=AllAgents()
    )
    r = orch.run()
    assert r.agent_errors == ["broken_agent: model timeout"] and len(r.findings) == 5
    assert any(e["event"] == "agent_failed" for e in r.audit.entries)


def test_policy_routes_by_cost_and_kind(crisis):
    p = ApprovalPolicy()
    roles = {r.id: p.required_role(r) for r in crisis.recommendations}
    by_kind = {r.kind: r for r in crisis.recommendations}
    assert roles[by_kind["schedule"].id] == "executive_committee"
    assert all(
        roles[r.id] == "commercial_lead"
        for r in crisis.recommendations
        if r.kind == "contract" and r.cost_musd <= 5
    )
    assert any(v is None for v in roles.values())


def test_small_actions_run_automatically_and_large_ones_wait():
    r = Orchestrator("crisis").run()
    executed = set(r.queue.executed)
    assert executed and all(i not in r.queue.items for i in executed)
    assert all(q.status == "pending" for q in r.queue.items.values()) and not executed & set(
        r.queue.items
    )


def test_role_enforced_and_executive_override():
    orch = Orchestrator("crisis")
    r = orch.run()
    big = next(i for i, q in r.queue.items.items() if q.role == "executive_committee")
    with pytest.raises(NotAuthorized):
        orch.queue.decide(big, "pd1", "approve")
    with pytest.raises(NotAuthorized):
        orch.queue.decide(big, "intern", "approve")
    assert big not in orch.queue.executed
    orch.queue.decide(big, "ec1", "approve", "go")
    assert big in orch.queue.executed
    with pytest.raises(ValueError, match="already"):
        orch.queue.decide(big, "ec1", "approve")


def test_reject_does_not_execute_and_everything_is_audited():
    orch = Orchestrator("crisis")
    r = orch.run()
    cl = next(i for i, q in r.queue.items.items() if q.role == "commercial_lead")
    orch.queue.decide(cl, "cl1", "reject", "not now")
    assert cl not in orch.queue.executed
    events = [e["event"] for e in r.audit.entries]
    assert "approval_decision" in events and "approval_denied" not in events
    assert AuditLog.verify(r.audit.entries) == (True, None)
    with pytest.raises(KeyError):
        orch.queue.decide("R-99", "ec1", "approve")


def test_queue_rejects_bad_decisions():
    q = ApprovalQueue(AuditLog())
    q.submit(Recommendation("a", "cost", "x", "y", 3.0, 5.0, id="R-01"), "program_director")
    with pytest.raises(ValueError):
        q.decide("R-01", "pd1", "maybe")


def test_whole_run_is_deterministic():
    a, b = Orchestrator("crisis").run(), Orchestrator("crisis").run()
    assert a.audit.entries == b.audit.entries
