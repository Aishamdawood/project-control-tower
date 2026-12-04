"""Command line: run, tools, audit."""

from __future__ import annotations

import argparse
import json

from .approvals import NotAuthorized
from .audit import AuditLog
from .orchestrator import Orchestrator
from .scenario import SCENARIOS, build_scenario
from .tools import build_servers


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ctower", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="Run the control tower on a scenario")
    r.add_argument("--scenario", default="crisis", choices=SCENARIOS)
    r.add_argument("--decide", action="append", default=[], metavar="REC:approve|reject:USER")
    r.add_argument("--json", action="store_true")
    t = sub.add_parser("tools", help="List the tools exposed by the tool servers")
    t.add_argument("--scenario", default="crisis", choices=SCENARIOS)
    a = sub.add_parser("audit", help="Show and verify the audit trail of a run")
    a.add_argument("--scenario", default="crisis", choices=SCENARIOS)
    a.add_argument("--tail", type=int, default=12)
    return parser


def _report(result) -> str:
    lines = [f"Control tower, scenario '{result.scenario}'", "=" * 34,
             f"Agents woken by triage: {', '.join(result.planned) or 'none (all indicators healthy)'} | tool calls: {result.tool_calls}", ""]  # fmt: skip
    for f in result.findings:
        lines += [
            f"[{f.severity.upper():<8}] {f.id} {f.title} ({f.agent})",
            f"           {f.detail}",
        ]
    if result.recommendations:
        lines += ["", f"{'Rec':<6}{'Priority':>9}{'Cost':>7}{'Benefit':>9}  Status / approver"]
        for r in result.recommendations:
            q = result.queue.items.get(r.id)
            state = (
                r.status
                if r.status == "deferred"
                else (f"{q.status} ({q.role})" if q else "auto-approved and executed")
            )
            lines += [
                f"{r.id:<6}{r.priority:>9.1f}{r.cost_musd:>6.1f}M{r.benefit_musd:>8.1f}M  {state}",
                f"      {r.action}",
            ]
            if r.note:
                lines.append(f"      note: {r.note}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "tools":
        for srv in build_servers(build_scenario(args.scenario)):
            for spec in srv.list_tools():
                print(f"{spec.name:<30} {spec.description}")
        return 0
    orch = Orchestrator(args.scenario)
    result = orch.run()
    if args.command == "audit":
        ok, bad = AuditLog.verify(result.audit.entries)
        for e in result.audit.entries[-args.tail :]:
            print(f"#{e['seq']:<3} {e['actor']:<15} {e['event']:<20} {e['hash'][:12]}")
        print(
            f"\nchain intact: {ok}"
            + (
                f" (first bad entry {bad})"
                if bad is not None
                else f" ({len(result.audit.entries)} entries)"
            )
        )
        return 0
    for spec in args.decide:
        rec_id, decision, user = spec.split(":")
        try:
            orch.queue.decide(rec_id, user, decision)
        except (NotAuthorized, KeyError, ValueError) as exc:
            print(f"! {exc}")
    print(json.dumps(result.to_dict(), indent=1) if args.json else _report(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
