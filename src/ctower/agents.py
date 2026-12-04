"""Specialist agents. Each reads its own domain through an allow-listed tool client and returns
findings (with evidence) and recommendations (with cost and benefit estimates).

The agents here are deterministic rule-based policies so that every result is reproducible and
testable. The ``Agent.run`` interface is the seam where a language-model policy could be plugged in;
the tool allow-lists, approvals and audit trail would apply to it unchanged.

Cost and benefit figures use clearly named, illustrative constants.
"""

from __future__ import annotations

from dataclasses import dataclass, field

DELAY_COST_PER_DAY = 0.6  # MUSD per day of delay (liquidated damages plus owner's cost of delay)
RECOVERY_COST_PER_DAY = 0.25  # MUSD per day recovered through acceleration
RECOVERY_EFFECTIVENESS = 0.6  # share of slip that acceleration can recover
MAX_RECOVERABLE_DAYS = 45


@dataclass(frozen=True)
class Finding:
    agent: str
    severity: str  # info | warning | critical
    title: str
    detail: str
    evidence: list[dict] = field(default_factory=list)
    id: str = ""


@dataclass(frozen=True)
class Recommendation:
    agent: str
    kind: str  # schedule | cost | contract | risk
    action: str
    rationale: str
    cost_musd: float
    benefit_musd: float
    days_saved: float = 0.0
    finding_title: str = ""
    id: str = ""
    status: str = "proposed"
    note: str = ""
    priority: float = 0.0


class Agent:
    name = "agent"
    allowed: set[str] = set()

    def run(
        self, tools
    ) -> tuple[list[Finding], list[Recommendation]]:  # pragma: no cover - interface
        raise NotImplementedError


def _ev(tool: str, summary: str) -> dict:
    return {"tool": tool, "summary": summary}


class ScheduleAgent(Agent):
    name = "schedule_agent"
    allowed = {"schedule.status", "schedule.forecast_finish"}

    def run(self, tools):
        st, fc = tools.call("schedule.status"), tools.call("schedule.forecast_finish")
        if st["spi"] >= 0.95:
            return [], []
        sev = "critical" if st["spi"] < 0.85 else "warning"
        crit = sorted((b for b in st["behind"] if b["critical"]), key=lambda b: -b["slip_days"])
        title = "Critical path is slipping"
        finding = Finding(self.name, sev, title,
                          f"SPI {st['spi']:.2f}. {len(st['behind'])} activities are behind plan; critical-path slip is "
                          f"{fc['slip_days']:.0f} days (forecast finish day {fc['forecast_finish']} vs {fc['planned_finish']}).",
                          [_ev("schedule.status", f"SPI {st['spi']:.2f}"), _ev("schedule.forecast_finish", f"slip {fc['slip_days']:.0f} days")])  # fmt: skip
        recs = []
        if crit:
            worst = crit[0]
            saved = round(min(worst["slip_days"], MAX_RECOVERABLE_DAYS) * RECOVERY_EFFECTIVENESS, 1)
            recs.append(Recommendation(
                self.name, "schedule", f"Add a second shift on {worst['name']} for the recovery window",
                f"{worst['name']} is {worst['slip_days']:.0f} days behind and critical; acceleration should recover about {saved:.0f} days.",
                round(saved * RECOVERY_COST_PER_DAY, 1), round(saved * DELAY_COST_PER_DAY, 1), saved, title))  # fmt: skip
        return [finding], recs


class CostAgent(Agent):
    name = "cost_agent"
    allowed = {"cost.evm_summary", "cost.line_variances", "cost.contingency_status"}

    def run(self, tools):
        evm, lines, cont = (
            tools.call("cost.evm_summary"),
            tools.call("cost.line_variances", min_overrun_pct=10),
            tools.call("cost.contingency_status"),
        )
        if evm["cpi"] >= 0.97:
            return [], []
        sev = "critical" if evm["cpi"] < 0.88 else "warning"
        names = ", ".join(x["name"] for x in lines["lines"]) or "none above 10%"
        title = "Cost performance is below plan"
        finding = Finding(self.name, sev, title,
                          f"CPI {evm['cpi']:.2f}. Estimate at completion {evm['eac']:.0f} MUSD against {evm['bac']:.0f} MUSD "
                          f"({evm['vac']:+.0f} MUSD). Overrunning lines: {names}. Contingency remaining {cont['remaining']:.0f} MUSD.",
                          [_ev("cost.evm_summary", f"CPI {evm['cpi']:.2f}, EAC {evm['eac']:.0f}"), _ev("cost.line_variances", f"{len(lines['lines'])} lines over 10%"),
                           _ev("cost.contingency_status", f"{cont['remaining']:.0f} MUSD left")])  # fmt: skip
        overrun = sum(x["overrun_musd"] for x in lines["lines"])
        recs = [Recommendation(self.name, "cost", "Re-baseline the forecast and freeze discretionary scope on overrunning lines",
                               "Stops the overrun compounding while the recovery plan is agreed.", 0.3, round(0.1 * abs(evm["vac"]), 1), 0.0, title),
                Recommendation(self.name, "cost", "Run value engineering on the overrunning procurement and civil packages",
                               f"Targets about 4% savings on {overrun:.0f} MUSD of overrun lines.", 0.5, round(0.04 * overrun * 5, 1), 0.0, title)]  # fmt: skip
        return [finding], recs


class ContractAgent(Agent):
    name = "contract_agent"
    allowed = {"contracts.open_exposure", "contracts.aged_change_orders", "contracts.claims"}

    def run(self, tools):
        exp, aged, claims = (
            tools.call("contracts.open_exposure"),
            tools.call("contracts.aged_change_orders", min_age_days=30),
            tools.call("contracts.claims"),
        )
        findings, recs = [], []
        if exp["total_musd"] >= 5:
            sev = "critical" if exp["total_musd"] >= 10 else "warning"
            title = "Commercial exposure is building"
            findings.append(Finding(self.name, sev, title,
                                    f"Pending change orders {exp['pending_co_musd']:.1f} MUSD plus open claims {exp['open_claims_musd']:.1f} MUSD "
                                    f"({exp['total_musd']:.1f} MUSD).",
                                    [_ev("contracts.open_exposure", f"{exp['total_musd']:.1f} MUSD")]))  # fmt: skip
            if aged["change_orders"]:
                recs.append(Recommendation(self.name, "contract", "Convene a weekly commercial decision forum to clear aged change orders",
                                           f"{len(aged['change_orders'])} change orders worth {aged['value_musd']:.1f} MUSD have been open 30+ days; unresolved orders become claims.",
                                           0.2, round(0.15 * aged["value_musd"] * 4, 1), 0.0, title))  # fmt: skip
            if claims["claims"]:
                total = sum(c["value"] for c in claims["claims"])
                recs.append(Recommendation(self.name, "contract", f"Open commercial negotiation on {len(claims['claims'])} claims and reserve {total * 0.6:.1f} MUSD",
                                           "Early negotiation typically settles below the claimed value.", 0.4, round(0.2 * total, 1), 0.0, title))  # fmt: skip
        owner = [c for c in claims["claims"] if c["basis"].startswith("owner-caused")]
        if owner:
            findings.append(Finding(self.name, "critical", "A claim alleges Owner-caused delay",
                                    f"{owner[0]['id']} ({owner[0]['value']:.1f} MUSD): {owner[0]['basis']}. This points at an Owner-side root cause.",
                                    [_ev("contracts.claims", f"{owner[0]['id']} owner-caused")]))  # fmt: skip
        return findings, recs


class RiskAgent(Agent):
    name = "risk_agent"
    allowed = {"risk.exposure", "risk.top", "risk.mitigations", "cost.contingency_status"}

    def run(self, tools):
        exp, top, opts, cont = (
            tools.call("risk.exposure"),
            tools.call("risk.top", n=3),
            tools.call("risk.mitigations"),
            tools.call("cost.contingency_status"),
        )
        ratio = exp["expected_musd"] / cont["remaining"] if cont["remaining"] else 99.0
        if ratio < 0.6:
            return [], []
        sev = "critical" if ratio >= 1.0 else "warning"
        title = (
            "Risk exposure exceeds contingency headroom"
            if ratio >= 1.0
            else "Risk exposure is consuming contingency"
        )
        names = "; ".join(f"{r['title']} ({r['expected_musd']:.1f} MUSD)" for r in top["risks"])
        finding = Finding(self.name, sev, title,
                          f"Expected exposure {exp['expected_musd']:.1f} MUSD and {exp['expected_days']:.0f} days against {cont['remaining']:.0f} MUSD remaining contingency. Top risks: {names}.",
                          [_ev("risk.exposure", f"{exp['expected_musd']:.1f} MUSD"), _ev("risk.top", f"top 3: {top['risks'][0]['id']}..."),
                           _ev("cost.contingency_status", f"{cont['remaining']:.0f} MUSD left")])  # fmt: skip
        recs = []
        for o in [
            o
            for o in opts["options"]
            if o["benefit_musd"] + o["days_saved"] * DELAY_COST_PER_DAY > o["cost_musd"]
        ][:2]:
            recs.append(Recommendation(self.name, "risk", f"Mitigate: {o['title']}",
                                       f"Cuts expected exposure by {o['benefit_musd']:.1f} MUSD and {o['days_saved']:.0f} days for {o['cost_musd']:.1f} MUSD.",
                                       o["cost_musd"], round(o["benefit_musd"] + o["days_saved"] * DELAY_COST_PER_DAY, 1), o["days_saved"], title))  # fmt: skip
        return [finding], recs


DEFAULT_AGENTS = [ScheduleAgent, CostAgent, ContractAgent, RiskAgent]
