# Multi-Agent Project Control Tower

![CI](https://github.com/Aishamdawood/project-control-tower/actions/workflows/ci.yml/badge.svg)
**[Live demo](https://aishamdawood.github.io/project-control-tower/)** · Python 3.10+ · zero runtime dependencies · MIT

Four **specialist agents** (schedule, cost, contracts, risk) watch a capital project through
**tool servers**, an **orchestrator** merges and ranks what they find into recovery actions, **people
approve** anything significant, and every step is written to a **tamper-evident audit trail**.

> **Scope note:** the project data is **synthetic**, and the agents are **deterministic rule-based
> policies**, so every run is reproducible and testable. **No language model is called.** The
> `Agent.run` interface is the seam where a model-driven policy could be plugged in; the tool
> allow-lists, approval gates, and audit trail would apply to it unchanged. Cost and benefit figures
> use clearly named illustrative constants.

## What it does

1. **MCP-style tool servers.** Four servers expose 11 tools with names, descriptions, and JSON-schema
   inputs, and are called by name with validated arguments, returning `content` plus an `isError`
   flag. This mirrors the *shape* of the Model Context Protocol (discovery plus schema-validated
   calls); it does not implement the wire protocol.
2. **Least privilege.** An agent holds a tool client limited to an allow-list (for example the cost
   agent cannot call contract tools). Denied calls are blocked and audited.
3. **Specialist agents.** Each returns **findings with evidence** (which tool said what) and
   **recommendations** with cost, benefit, and days saved.
4. **Orchestrator.** A **triage planner** runs cheap checks and wakes only the agents whose domain
   shows a problem. Results are merged, **ranked by benefit per cost** weighted by severity, **funded
   against remaining contingency**, and checked for **cross-agent conflicts** (for example, an
   acceleration recommendation while cost performance is critical is flagged as conditional). A failing
   agent is isolated and does not stop the others.
5. **Human-in-the-loop approvals.** Policy routes each action: small ones run automatically, larger
   ones need a program director, anything touching a contract needs a commercial lead, and the biggest
   need the executive committee. Nothing above the limit executes without a person.
6. **Tamper-evident audit trail.** A SHA-256 hash chain covers every tool call, finding,
   recommendation, approval, denial, and execution. Edit or delete any entry and verification fails.

## Architecture

```mermaid
flowchart LR
  T[Tool servers<br/>schedule, cost, contracts, risk] --> C[Tool client<br/>allow-list, audit]
  C --> A[Specialist agents]
  A --> O[Orchestrator<br/>triage, rank, fund, conflicts]
  O --> Q[Approval queue<br/>role-gated humans]
  Q --> X[Executor]
  A --> L[Audit log<br/>hash-chained]
  Q --> L
  L --> V[Verification]
```

## Technology

| Technology | Used for |
|---|---|
| **Python 3.10+ (standard library only)** | Frozen dataclasses for findings and recommendations; nothing to install |
| **Multi-agent orchestration** | A planner (triage), isolated agents, merge and rank, funding check, conflict notes |
| **MCP-style tool servers** | `list_tools` and `call_tool` with JSON-schema argument validation (types, required, defaults, rejected unknowns, booleans refused as integers) |
| **Least-privilege access** | Per-agent tool allow-lists enforced in the client, with denials audited |
| **Role-based approvals** | Policy by cost and action kind, an executive override, and decisions that cannot be repeated |
| **Hash-chained audit log** | SHA-256 over canonical JSON of each entry plus the previous hash; floats are refused so hashes are identical in every language |
| **Web Crypto API (demo)** | The browser re-verifies the Python-built chain and extends it with new approvals |
| **pytest + ruff** | 30 tests: tool validation, allow-lists, each agent's planted finding, a silent healthy project, ranking, funding deferral, conflict flag, failure isolation, role enforcement, four kinds of tampering, determinism, CLI |
| **GitHub Actions** | Lint and tests on Python 3.10 to 3.12 for every push |

## Quickstart

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

ctower run --scenario crisis                  # findings, ranked actions, approvals
ctower run --scenario healthy                 # triage wakes no agents
ctower tools                                  # discover the tools
ctower audit                                  # verify the audit chain
ctower run --scenario crisis --decide R-07:approve:pd1 --decide R-07:approve:ec1
```

Scenarios: `healthy`, `cost`, `delay`, `claims`, `crisis`.

### A crisis scenario

```text
Control tower, scenario 'crisis'
==================================
Agents woken by triage: schedule_agent, cost_agent, contract_agent, risk_agent | tool calls: 17

[WARNING ] F-01 Critical path is slipping (schedule_agent)
           SPI 0.87. 3 activities are behind plan; critical-path slip is 36 days (forecast finish day 756 vs 720).
[CRITICAL] F-02 Cost performance is below plan (cost_agent)
           CPI 0.86. Estimate at completion 584 MUSD against 500 MUSD (-84 MUSD). Overrunning lines: Long-lead equipment procurement, Civil works. Contingency remaining 18 MUS
[CRITICAL] F-03 Commercial exposure is building (contract_agent)
           Pending change orders 6.7 MUSD plus open claims 11.5 MUSD (18.2 MUSD).
[CRITICAL] F-04 A claim alleges Owner-caused delay (contract_agent)
           CL-3 (6.5 MUSD): owner-caused delay: late design review. This points at an Owner-side root cause.
[CRITICAL] F-05 Risk exposure exceeds contingency headroom (risk_agent)
           Expected exposure 38.4 MUSD and 92 days against 18 MUSD remaining contingency. Top risks: Long-lead equipment delivery slips (11.7 MUSD); Labour productivity below 

Rec    Priority   Cost  Benefit  Status / approver
R-01       42.0   0.3M     8.4M  auto-approved and executed
      Re-baseline the forecast and freeze discretionary scope on overrunning lines
R-02       25.5   0.2M     3.4M  pending (commercial_lead)
      Convene a weekly commercial decision forum to clear aged change orders
R-03       23.1   0.5M     7.7M  auto-approved and executed
      Mitigate: Late design approvals by the Owner
R-04       20.4   0.5M     6.8M  auto-approved and executed
      Run value engineering on the overrunning procurement and civil packages
R-05       13.5   2.0M    18.0M  pending (program_director)
      Mitigate: Long-lead equipment delivery slips
R-06        8.6   0.4M     2.3M  pending (commercial_lead)
      Open commercial negotiation on 2 claims and reserve 6.9 MUSD
R-07        2.4   5.4M    13.0M  pending (executive_committee)
      Add a second shift on Civil works for the recovery window
      note: Conditional: acceleration adds spend while cost performance is critical; approve only with a contingency release
```

### Role enforcement from the command line

```text
! pd1 cannot decide R-07; it needs executive_committee
R-07        2.4   5.4M    13.0M  approved (executive_committee)
```

The program director is refused on R-07 (an executive-committee decision); the executive committee
approves it, and both attempts are in the audit trail.

### Discoverable tools

```text
schedule.status                Schedule performance index and activities behind plan
schedule.forecast_finish       Forecast finish from critical-activity slip
cost.evm_summary               Earned value summary: CPI, EAC, variance at completion
cost.line_variances            Cost lines overrunning by at least a percentage
cost.contingency_status        Contingency total, drawn and remaining
contracts.open_exposure        Pending change orders plus open claims
contracts.aged_change_orders   Pending change orders older than N days
contracts.claims               Open contractor claims
risk.exposure                  Probability-weighted cost and schedule exposure
risk.top                       Top risks by expected cost
risk.mitigations               Mitigation options ranked by benefit per cost
```

### Audit verification

```text
#35  orchestrator    approval_requested   3961bbf8dcc6
#36  orchestrator    approval_requested   6e05b6f69fcd
#37  orchestrator    approval_requested   00cb6d5e29fc
#38  orchestrator    run_finished         7dfbc9ea3a59

chain intact: True (39 entries)
```

## How an action is ranked

`priority = benefit / max(cost, 0.2) x severity weight` (critical 1.5, warning 1.0). Actions are then
funded in rank order against the contingency still available; those that would exceed it are
**deferred** rather than approved. The constants (delay cost per day, recovery cost, effectiveness) are
named at the top of `agents.py`.

## Project layout

```text
src/ctower/  scenario.py, tools.py (servers, client), agents.py, orchestrator.py, approvals.py,
             audit.py, cli.py
tests/       audit and scenarios, tools and agents, orchestrator and approvals, CLI
docs/        index.html (front page + demo), architecture.md
```

## Live demo (GitHub Pages)

In the repository settings choose **Pages**, then **Deploy from a branch**, branch `main`, folder
`/docs`. The page appears at `https://aishamdawood.github.io/project-control-tower/`.

## Limitations and roadmap

- Rule-based agents on synthetic data; the schedule logic is a simplified slip estimate, not a full
  critical-path model.
- Planned: an LLM-backed `Agent` that uses the same tool client, with the approval and audit layers
  unchanged; real tool servers over the Model Context Protocol; and connections to the schedule risk
  engine, contract intelligence, and integration hub in this portfolio.
- The audit log is in memory; a production version would persist it and anchor chain heads externally.

## License

MIT
