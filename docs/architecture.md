# Architecture and method

```mermaid
flowchart LR
  T[Tool servers] --> C[Tool client]
  C --> A[Agents]
  A --> O[Orchestrator]
  O --> Q[Approval queue]
  Q --> X[Executor]
  A --> L[Audit log]
  Q --> L
```

## Run loop (`orchestrator.py`)

1. **Triage.** A planner with its own small allow-list checks SPI, CPI, commercial exposure, and risk
   against contingency, and selects the agents whose domain needs attention.
2. **Agents.** Each agent builds a tool client limited to its allow-list, calls tools, and returns
   findings (with the tool calls as evidence) and recommendations. An exception in one agent is
   recorded and skipped.
3. **Merge and rank.** Findings get ids; recommendations get a priority of benefit per cost weighted
   by the severity of the finding they address.
4. **Fund.** Actions are accepted in rank order while their cumulative cost fits the remaining
   contingency; the rest are deferred. A schedule-acceleration action is flagged as conditional when
   the cost agent reports critical performance.
5. **Approve.** Policy maps each action to a required role or to automatic execution. Pending actions
   enter the queue; decisions are role-checked, one-shot, and audited.
6. **Audit.** Entries chain by hash. `AuditLog.verify` returns the index of the first bad entry.

## Tool servers

`ToolServer.register(spec, fn)`; `list_tools()` returns specs with input schemas; `call_tool(name,
args)` validates arguments and returns `{"isError": bool, "content": ...}`. This follows the shape of
MCP tool discovery and invocation without the transport, so servers could later be wrapped for real.

## Design decisions

- **Deterministic agents first.** Reproducible behaviour makes the governance layers testable. The
  layers matter more than the policy inside the agent.
- **Authority sits outside the agent.** Allow-lists, approvals, and audit apply however the agent
  decides, which is what makes a model-driven agent safe to add.
- **No floats in the audit log**, so hashes match across languages.

## Known limitations

See the README.
