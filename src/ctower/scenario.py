"""Synthetic project state for the control tower. ILLUSTRATIVE ONLY.

A USD 500M process-unit project, 300 days into a 720-day schedule. Scenarios inject problems:
``healthy``, ``cost`` (price escalation), ``delay`` (critical activities behind plan),
``claims`` (aged change orders and claims) and ``crisis`` (all of them).
"""

from __future__ import annotations

# id, name, start, finish, critical, budget (MUSD)
ACTIVITIES = [
    ("ENG", "Detailed engineering", 0, 200, False, 40), ("PROC", "Long-lead equipment procurement", 60, 260, True, 120),
    ("CIV", "Civil works", 120, 360, True, 70), ("STL", "Structural steel", 200, 420, True, 60),
    ("MECH", "Mechanical installation", 300, 540, True, 90), ("PIP", "Piping", 340, 600, False, 50),
    ("ELE", "Electrical and instrumentation", 400, 660, False, 40), ("COM", "Commissioning", 620, 720, True, 30),
]  # fmt: skip
DATA_DAY, PLANNED_FINISH, BAC = 300, 720, 500.0
SCENARIOS = ("healthy", "cost", "delay", "claims", "crisis")


def _planned_pct(start: int, finish: int) -> float:
    return max(0.0, min(100.0, (DATA_DAY - start) / (finish - start) * 100))


def build_scenario(name: str = "crisis") -> dict:
    if name not in SCENARIOS:
        raise ValueError(f"unknown scenario '{name}'")
    delay = name in ("delay", "crisis")
    cost = name in ("cost", "crisis")
    claims = name in ("claims", "crisis")
    delays = {"PROC": 0.12, "CIV": 0.20, "STL": 0.25} if delay else {}
    cpi = {"PROC": 0.80, "CIV": 0.85, "STL": 0.95} if cost else {}

    activities, lines = [], []
    for aid, title, start, finish, critical, budget in ACTIVITIES:
        planned = _planned_pct(start, finish)
        actual = round(planned * (1 - delays.get(aid, 0.0)), 1)
        activities.append({"id": aid, "name": title, "start": start, "finish": finish, "critical": critical,
                           "planned_pct": round(planned, 1), "actual_pct": actual, "budget": float(budget)})  # fmt: skip
        ev = budget * actual / 100
        lines.append({"code": aid, "name": title, "budget": float(budget), "pv": round(budget * planned / 100, 2),
                      "ev": round(ev, 2), "ac": round(ev / cpi.get(aid, 1.0), 2)})  # fmt: skip

    pending = ([{"id": "CO-17", "value": 3.2, "age_days": 62, "days": 20}, {"id": "CO-21", "value": 2.4, "age_days": 48, "days": 10},
                {"id": "CO-22", "value": 1.1, "age_days": 15, "days": 0}] if claims
               else [{"id": "CO-22", "value": 0.4, "age_days": 12, "days": 0}])  # fmt: skip
    risk_scale = 1.0 if name != "healthy" else 0.45
    if name in ("crisis", "delay"):
        risk_scale = 1.3
    risks = [
        ("R1", "Long-lead equipment delivery slips", 0.50, 18.0, 45, 2.0, 0.25), ("R2", "Structural steel price escalation", 0.60, 8.0, 0, 1.2, 0.40),
        ("R3", "Labour productivity below plan", 0.45, 12.0, 30, 1.5, 0.30), ("R4", "Late design approvals by the Owner", 0.40, 6.0, 25, 0.5, 0.15),
        ("R5", "Adverse ground conditions", 0.20, 15.0, 40, 1.0, 0.10), ("R6", "Contractor insolvency", 0.05, 40.0, 120, 0.8, 0.03),
        ("R7", "Permit renewal delay", 0.25, 4.0, 20, 0.3, 0.10), ("R8", "Extreme weather season", 0.35, 5.0, 15, 0.6, 0.30),
    ]  # fmt: skip
    return {
        "project": {"name": "Process Unit A", "bac": BAC, "data_day": DATA_DAY, "planned_finish": PLANNED_FINISH,
                    "contingency_total": 40.0, "contingency_drawn": 22.0 if name in ("crisis", "cost") else 10.0,
                    "ld_per_day": 0.2},  # fmt: skip
        "activities": activities, "cost_lines": lines,
        "contracts": [
            {"id": "EPC-1", "vendor": "Main EPC contractor", "value": 280.0, "pending_cos": pending,
             "claims": ([{"id": "CL-3", "value": 6.5, "basis": "owner-caused delay: late design review"},
                         {"id": "CL-4", "value": 5.0, "basis": "disruption"}] if claims else [])},  # fmt: skip
            {"id": "SUP-2", "vendor": "Equipment supplier", "value": 90.0, "pending_cos": [], "claims": []},
        ],
        "risks": [{"id": i, "title": t, "p": round(min(0.95, p * risk_scale), 2), "impact_musd": m, "impact_days": d,
                   "mitigation_cost": mc, "p_after": pa} for i, t, p, m, d, mc, pa in risks],
    }  # fmt: skip
