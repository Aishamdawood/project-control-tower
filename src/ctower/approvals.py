"""Human-in-the-loop approvals. Nothing above the auto-approval limit executes without a person."""

from __future__ import annotations

from dataclasses import dataclass

from .agents import Recommendation
from .audit import AuditLog

DIRECTORY = {
    "pd1": {"program_director"}, "cl1": {"commercial_lead"}, "ec1": {"executive_committee"}, "intern": set(),
}  # fmt: skip


class NotAuthorized(Exception):
    pass


@dataclass(frozen=True)
class ApprovalPolicy:
    auto_limit_musd: float = 1.0
    director_limit_musd: float = 5.0

    def required_role(self, rec: Recommendation) -> str | None:
        """Which role must approve? ``None`` means the action is small enough to run automatically."""
        if rec.cost_musd > self.director_limit_musd:
            return "executive_committee"
        if rec.kind == "contract":
            return "commercial_lead"  # anything touching a contract needs a commercial owner
        if rec.cost_musd > self.auto_limit_musd:
            return "program_director"
        return None


@dataclass
class QueueItem:
    rec: Recommendation
    role: str
    status: str = "pending"  # pending | approved | rejected
    decided_by: str = ""
    comment: str = ""


class ApprovalQueue:
    def __init__(self, audit: AuditLog, directory: dict[str, set[str]] | None = None) -> None:
        self.audit, self.directory = audit, directory or DIRECTORY
        self.items: dict[str, QueueItem] = {}
        self.executed: list[str] = []

    def submit(self, rec: Recommendation, role: str) -> None:
        self.items[rec.id] = QueueItem(rec, role)
        self.audit.append(
            "orchestrator",
            "approval_requested",
            {"rec": rec.id, "role": role, "cost_musd": f"{rec.cost_musd:.1f}"},
        )

    def execute(self, rec: Recommendation, how: str) -> None:
        self.executed.append(rec.id)
        self.audit.append(
            "executor", "executed", {"rec": rec.id, "action": rec.action, "authorised_by": how}
        )

    def decide(self, rec_id: str, user: str, decision: str, comment: str = "") -> QueueItem:
        if decision not in ("approve", "reject"):
            raise ValueError("decision must be 'approve' or 'reject'")
        item = self.items.get(rec_id)
        if item is None:
            raise KeyError(rec_id)
        if item.status != "pending":
            raise ValueError(f"{rec_id} is already {item.status}")
        roles = self.directory.get(user, set())
        if item.role not in roles and "executive_committee" not in roles:
            self.audit.append(user, "approval_denied", {"rec": rec_id, "needs": item.role})
            raise NotAuthorized(f"{user} cannot decide {rec_id}; it needs {item.role}")
        item.status = "approved" if decision == "approve" else "rejected"
        item.decided_by, item.comment = user, comment
        self.audit.append(
            user, "approval_decision", {"rec": rec_id, "decision": decision, "comment": comment}
        )
        if item.status == "approved":
            self.execute(item.rec, user)
        return item
