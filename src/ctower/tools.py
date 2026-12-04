"""Tool servers with MCP-style semantics: list tools (with input schemas) and call them by name.

This mirrors the shape of the Model Context Protocol (tool discovery plus schema-validated calls
that return content and an error flag) without implementing the wire protocol. Each server owns one
domain, and agents reach servers only through an allow-listed client (least privilege).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .audit import AuditLog

_TYPES = {"integer": int, "number": (int, float), "string": str, "boolean": bool}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict  # {"properties": {name: {"type": ..., "default": ...}}, "required": [...]}


def validate_args(spec: ToolSpec, args: dict) -> dict:
    props = spec.input_schema.get("properties", {})
    unknown = set(args) - set(props)
    if unknown:
        raise ValueError(f"unknown arguments: {', '.join(sorted(unknown))}")
    out = {}
    for name, p in props.items():
        if name in args:
            value = args[name]
            if (
                isinstance(value, bool)
                and p["type"] != "boolean"
                or not isinstance(value, _TYPES[p["type"]])
            ):
                raise ValueError(f"argument '{name}' must be {p['type']}")
            out[name] = value
        elif name in spec.input_schema.get("required", []):
            raise ValueError(f"missing required argument '{name}'")
        elif "default" in p:
            out[name] = p["default"]
    return out


class ToolServer:
    def __init__(self, name: str, state: dict) -> None:
        self.name, self.state = name, state
        self._tools: dict[str, tuple[ToolSpec, Callable]] = {}

    def register(self, spec: ToolSpec, fn: Callable) -> None:
        self._tools[spec.name] = (spec, fn)

    def list_tools(self) -> list[ToolSpec]:
        return [s for s, _ in self._tools.values()]

    def call_tool(self, name: str, args: dict | None = None) -> dict:
        if name not in self._tools:
            return {"isError": True, "content": {"error": f"unknown tool '{name}'"}}
        spec, fn = self._tools[name]
        try:
            return {"isError": False, "content": fn(**validate_args(spec, args or {}))}
        except ValueError as exc:
            return {"isError": True, "content": {"error": str(exc)}}


def _schema(**props) -> dict:
    return {"properties": props, "required": [k for k, v in props.items() if "default" not in v]}


def schedule_server(state: dict) -> ToolServer:
    s = ToolServer("schedule", state)
    acts, project = state["activities"], state["project"]

    def slip(a: dict) -> float:
        return max(0.0, (a["planned_pct"] - a["actual_pct"]) / 100 * (a["finish"] - a["start"]))

    def status() -> dict:
        pv = sum(a["budget"] * a["planned_pct"] for a in acts)
        ev = sum(a["budget"] * a["actual_pct"] for a in acts)
        behind = [{"id": a["id"], "name": a["name"], "critical": a["critical"], "slip_days": round(slip(a), 1)}
                  for a in acts if slip(a) >= 1]  # fmt: skip
        return {
            "spi": round(ev / pv, 3) if pv else 1.0,
            "data_day": project["data_day"],
            "behind": behind,
        }

    def forecast() -> dict:
        crit = max((slip(a) for a in acts if a["critical"]), default=0.0)
        return {"planned_finish": project["planned_finish"], "slip_days": round(crit, 1),
                "forecast_finish": round(project["planned_finish"] + crit)}  # fmt: skip

    s.register(
        ToolSpec(
            "schedule.status", "Schedule performance index and activities behind plan", _schema()
        ),
        status,
    )
    s.register(
        ToolSpec(
            "schedule.forecast_finish", "Forecast finish from critical-activity slip", _schema()
        ),
        forecast,
    )
    return s


def cost_server(state: dict) -> ToolServer:
    s = ToolServer("cost", state)
    lines, project = state["cost_lines"], state["project"]

    def evm() -> dict:
        ev, ac, pv = (sum(x[k] for x in lines) for k in ("ev", "ac", "pv"))
        cpi = ev / ac if ac else 1.0
        eac = project["bac"] / cpi if cpi else project["bac"]
        return {"bac": project["bac"], "pv": round(pv, 1), "ev": round(ev, 1), "ac": round(ac, 1), "cpi": round(cpi, 3),
                "eac": round(eac, 1), "vac": round(project["bac"] - eac, 1)}  # fmt: skip

    def variances(min_overrun_pct: int) -> dict:
        rows = []
        for x in lines:
            over = (x["ac"] / x["ev"] - 1) * 100 if x["ev"] else 0.0
            if over >= min_overrun_pct:
                rows.append(
                    {
                        "code": x["code"],
                        "name": x["name"],
                        "overrun_pct": round(over, 1),
                        "overrun_musd": round(x["ac"] - x["ev"], 1),
                    }
                )
        return {"lines": rows}

    def contingency() -> dict:
        total, drawn = project["contingency_total"], project["contingency_drawn"]
        return {"total": total, "drawn": drawn, "remaining": round(total - drawn, 1)}

    s.register(
        ToolSpec(
            "cost.evm_summary", "Earned value summary: CPI, EAC, variance at completion", _schema()
        ),
        evm,
    )
    s.register(
        ToolSpec(
            "cost.line_variances",
            "Cost lines overrunning by at least a percentage",
            _schema(min_overrun_pct={"type": "integer", "default": 10}),
        ),
        variances,
    )
    s.register(
        ToolSpec("cost.contingency_status", "Contingency total, drawn and remaining", _schema()),
        contingency,
    )
    return s


def contract_server(state: dict) -> ToolServer:
    s = ToolServer("contracts", state)
    contracts = state["contracts"]

    def exposure() -> dict:
        co = sum(c["value"] for k in contracts for c in k["pending_cos"])
        cl = sum(c["value"] for k in contracts for c in k["claims"])
        return {
            "pending_co_musd": round(co, 1),
            "open_claims_musd": round(cl, 1),
            "total_musd": round(co + cl, 1),
        }

    def aged(min_age_days: int) -> dict:
        rows = [
            {"contract": k["id"], **c}
            for k in contracts
            for c in k["pending_cos"]
            if c["age_days"] >= min_age_days
        ]
        return {"change_orders": rows, "value_musd": round(sum(r["value"] for r in rows), 1)}

    def claims() -> dict:
        return {"claims": [{"contract": k["id"], **c} for k in contracts for c in k["claims"]]}

    s.register(
        ToolSpec("contracts.open_exposure", "Pending change orders plus open claims", _schema()),
        exposure,
    )
    s.register(
        ToolSpec(
            "contracts.aged_change_orders",
            "Pending change orders older than N days",
            _schema(min_age_days={"type": "integer", "default": 30}),
        ),
        aged,
    )
    s.register(ToolSpec("contracts.claims", "Open contractor claims", _schema()), claims)
    return s


def risk_server(state: dict) -> ToolServer:
    s = ToolServer("risk", state)
    risks = state["risks"]

    def exposure() -> dict:
        return {"expected_musd": round(sum(r["p"] * r["impact_musd"] for r in risks), 1),
                "expected_days": round(sum(r["p"] * r["impact_days"] for r in risks), 1), "risks": len(risks)}  # fmt: skip

    def top(n: int) -> dict:
        ranked = sorted(risks, key=lambda r: -r["p"] * r["impact_musd"])[:n]
        return {
            "risks": [
                {
                    "id": r["id"],
                    "title": r["title"],
                    "expected_musd": round(r["p"] * r["impact_musd"], 1),
                }
                for r in ranked
            ]
        }

    def mitigations() -> dict:
        opts = [{"id": r["id"], "title": r["title"], "cost_musd": r["mitigation_cost"],
                 "benefit_musd": round((r["p"] - r["p_after"]) * r["impact_musd"], 2),
                 "days_saved": round((r["p"] - r["p_after"]) * r["impact_days"], 1)} for r in risks]  # fmt: skip
        return {
            "options": sorted(opts, key=lambda o: -o["benefit_musd"] / max(o["cost_musd"], 0.1))
        }

    s.register(
        ToolSpec("risk.exposure", "Probability-weighted cost and schedule exposure", _schema()),
        exposure,
    )
    s.register(
        ToolSpec(
            "risk.top", "Top risks by expected cost", _schema(n={"type": "integer", "default": 3})
        ),
        top,
    )
    s.register(
        ToolSpec("risk.mitigations", "Mitigation options ranked by benefit per cost", _schema()),
        mitigations,
    )
    return s


class ToolClient:
    """What an agent holds: access to the servers' tools, limited to an allow-list, with every call audited."""

    def __init__(
        self, servers: list[ToolServer], allowed: set[str], actor: str, audit: AuditLog
    ) -> None:
        self.index = {spec.name: srv for srv in servers for spec in srv.list_tools()}
        self.allowed, self.actor, self.audit = allowed, actor, audit
        self.calls = 0

    def call(self, name: str, **args) -> dict:
        if name not in self.allowed:
            self.audit.append(self.actor, "tool_denied", {"tool": name})
            raise PermissionError(f"{self.actor} may not call {name}")
        if name not in self.index:
            self.audit.append(self.actor, "tool_error", {"tool": name, "error": "unknown tool"})
            raise KeyError(name)
        result = self.index[name].call_tool(name, args)
        self.calls += 1
        self.audit.append(
            self.actor,
            "tool_call",
            {"tool": name, "args": {k: v for k, v in args.items()}, "error": result["isError"]},
        )
        if result["isError"]:
            raise ValueError(result["content"]["error"])
        return result["content"]


def build_servers(state: dict) -> list[ToolServer]:
    return [schedule_server(state), cost_server(state), contract_server(state), risk_server(state)]
