"""The orchestrator: plan, run agents, merge, rank, fund, route for approval, and audit."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Protocol

from .agents import DEFAULT_AGENTS, Agent, Finding, Recommendation
from .approvals import ApprovalPolicy, ApprovalQueue
from .audit import AuditLog
from .scenario import build_scenario
from .tools import ToolClient, build_servers

SEVERITY_WEIGHT = {"critical": 1.5, "warning": 1.0, "info": 0.5}


class Planner(Protocol):
    def select(self, tools: ToolClient, agents: list[Agent]) -> list[Agent]: ...


class AllAgents:
    def select(self, tools, agents):
        return agents


class TriagePlanner:
    """Runs cheap checks first and only wakes the agents whose domain shows a problem."""

    allowed = {
        "schedule.status",
        "cost.evm_summary",
        "contracts.open_exposure",
        "risk.exposure",
        "cost.contingency_status",
    }

    def select(self, tools, agents):
        spi, cpi = tools.call("schedule.status")["spi"], tools.call("cost.evm_summary")["cpi"]
        com, risk, cont = (
            tools.call("contracts.open_exposure")["total_musd"],
            tools.call("risk.exposure")["expected_musd"],
            tools.call("cost.contingency_status")["remaining"],
        )
        wanted = {
            "schedule_agent": spi < 0.95,
            "cost_agent": cpi < 0.97,
            "contract_agent": com >= 2.0,
            "risk_agent": risk >= 0.5 * cont,
        }
        return [a for a in agents if wanted.get(a.name, True)]


@dataclass
class RunResult:
    scenario: str
    planned: list[str]
    findings: list[Finding]
    recommendations: list[Recommendation]
    queue: ApprovalQueue
    audit: AuditLog
    tool_calls: int
    agent_errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        status = {i: q.status for i, q in self.queue.items.items()}
        return {
            "scenario": self.scenario,
            "planned": self.planned,
            "tool_calls": self.tool_calls,
            "agent_errors": self.agent_errors,
            "findings": [vars(f) for f in self.findings],
            "recommendations": [
                {
                    **vars(r),
                    "approval": status.get(r.id, "auto"),
                    "role": self.queue.items[r.id].role if r.id in self.queue.items else "",
                }
                for r in self.recommendations
            ],  # fmt: skip
        }


class Orchestrator:
    def __init__(self, scenario: str = "crisis", agents: list[Agent] | None = None, planner: Planner | None = None,
                 policy: ApprovalPolicy | None = None, directory: dict[str, set[str]] | None = None) -> None:  # fmt: skip
        self.scenario, self.state = scenario, build_scenario(scenario)
        self.agents = agents if agents is not None else [a() for a in DEFAULT_AGENTS]
        self.planner, self.policy = planner or TriagePlanner(), policy or ApprovalPolicy()
        self.audit = AuditLog()
        self.servers = build_servers(self.state)
        self.queue = ApprovalQueue(self.audit, directory)

    def run(self) -> RunResult:
        a = self.audit
        triage = ToolClient(self.servers, TriagePlanner.allowed, "planner", a)
        selected = self.planner.select(triage, self.agents)
        a.append(
            "orchestrator",
            "run_started",
            {"scenario": self.scenario, "selected": [x.name for x in selected]},
        )

        findings: list[Finding] = []
        recs: list[Recommendation] = []
        errors, calls = [], triage.calls
        for agent in selected:
            client = ToolClient(self.servers, agent.allowed, agent.name, a)
            try:
                f, r = agent.run(client)
            except Exception as exc:  # one failing agent must not stop the others
                errors.append(f"{agent.name}: {exc}")
                a.append(agent.name, "agent_failed", {"error": str(exc)})
                continue
            calls += client.calls
            findings += f
            recs += r

        findings = [replace(f, id=f"F-{i:02d}") for i, f in enumerate(findings, 1)]
        for f in findings:
            a.append(f.agent, "finding", {"id": f.id, "severity": f.severity, "title": f.title})
        sev = {f.title: f.severity for f in findings}
        ranked = sorted(
            (replace(r, priority=round(r.benefit_musd / max(r.cost_musd, 0.2) * SEVERITY_WEIGHT[sev.get(r.finding_title, "info")], 2)) for r in recs),
            key=lambda r: (-r.priority, r.action),
        )  # fmt: skip

        headroom = ToolClient(self.servers, {"cost.contingency_status"}, "orchestrator", a).call(
            "cost.contingency_status"
        )["remaining"]
        cost_critical = any(f.agent == "cost_agent" and f.severity == "critical" for f in findings)
        spent, final = 0.0, []
        for i, r in enumerate(ranked, 1):
            r = replace(r, id=f"R-{i:02d}")
            if spent + r.cost_musd > headroom:
                r = replace(
                    r,
                    status="deferred",
                    note="Deferred: would exceed the remaining contingency headroom",
                )
            else:
                spent += r.cost_musd
                if r.kind == "schedule" and cost_critical:
                    r = replace(
                        r,
                        note="Conditional: acceleration adds spend while cost performance is critical; approve only with a contingency release",
                    )
            final.append(r)
            a.append(
                "orchestrator",
                "recommendation",
                {"id": r.id, "kind": r.kind, "cost_musd": f"{r.cost_musd:.1f}", "status": r.status},
            )

        for r in final:
            if r.status == "deferred":
                continue
            role = self.policy.required_role(r)
            if role is None:
                self.queue.execute(r, "auto-approved by policy")
            else:
                self.queue.submit(r, role)
        a.append(
            "orchestrator",
            "run_finished",
            {
                "findings": str(len(findings)),
                "recommendations": str(len(final)),
                "pending": str(sum(q.status == "pending" for q in self.queue.items.values())),
            },
        )
        return RunResult(
            self.scenario, [x.name for x in selected], findings, final, self.queue, a, calls, errors
        )
