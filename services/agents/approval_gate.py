"""
AegisDX Human Approval Gate — Audit Ledger.

Enforces human sign-off gates before any autonomous recommendations or
auto-generated application adjustments touch production.
Architecture: §6 Illustrative Scenario.
"""
import os
import json
import time
import uuid
from typing import Dict, Any, List, Optional

APPROVALS_AUDIT_FILE = "human_approvals_audit.json"


class HumanApprovalGate:
    def __init__(self, audit_file: str = APPROVALS_AUDIT_FILE):
        self.audit_file = os.path.join(os.getcwd(), audit_file)
        self.tickets: Dict[str, Dict[str, Any]] = self._load_tickets()

    def _load_tickets(self) -> Dict[str, Dict[str, Any]]:
        if os.path.exists(self.audit_file):
            try:
                with open(self.audit_file, "r") as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

    def _save_tickets(self):
        with open(self.audit_file, "w") as f:
            json.dump(self.tickets, f, indent=2)

    def request_approval(self, description: str, proposed_changes: Dict[str, Any]) -> Dict[str, Any]:
        """Register a pending recommendation for human sign-off."""
        request_id = f"REQ-{str(uuid.uuid4())[:8].upper()}"
        ticket = {
            "request_id": request_id,
            "description": description,
            "proposed_changes": proposed_changes,
            "status": "PENDING",
            "timestamp": time.time(),
            "decision_timestamp": None
        }
        self.tickets[request_id] = ticket
        self._save_tickets()
        return ticket

    def approve_ticket(self, request_id: str) -> bool:
        """Approve the ticket and allow implementation."""
        if request_id not in self.tickets:
            return False
        self.tickets[request_id]["status"] = "APPROVED"
        self.tickets[request_id]["decision_timestamp"] = time.time()
        self._save_tickets()
        return True

    def deny_ticket(self, request_id: str) -> bool:
        """Deny the ticket, blocking implementation."""
        if request_id not in self.tickets:
            return False
        self.tickets[request_id]["status"] = "DENIED"
        self.tickets[request_id]["decision_timestamp"] = time.time()
        self._save_tickets()
        return True

    def get_ticket(self, request_id: str) -> Optional[Dict[str, Any]]:
        return self.tickets.get(request_id)

    def get_all_tickets(self) -> List[Dict[str, Any]]:
        return list(self.tickets.values())
