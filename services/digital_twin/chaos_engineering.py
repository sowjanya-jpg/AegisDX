"""
AegisDX Chaos Engineering and Self-Healing Engine.

Injects simulated faults into the Digital Twin environment and executes
closed-loop self-healing remediation routines to resolve outages.
Architecture: §4 Module 5.
"""
import os
import json
import time
import logging
from typing import Dict, Any, List, Optional
from mcp_framework.twin_client import DigitalTwinClient
from services.knowledge_graph.causal_graph import KnowledgeGraphLayer

logger = logging.getLogger("chaos_self_healing")
CHAOS_AUDIT_FILE = "chaos_self_healing_audit.json"


class ChaosEngineeringEngine:
    def __init__(self, twin_client: Optional[DigitalTwinClient] = None, knowledge_graph: Optional[KnowledgeGraphLayer] = None):
        self.twin_client = twin_client
        self.kg = knowledge_graph
        self.audit_log: List[Dict[str, Any]] = []

    def inject_failure(self, failure_type: str, target_id: str) -> Dict[str, Any]:
        """
        Inject a failure state into the twin environment.
        Supported failures:
        - "broker_timeout": Triggers a connection timeout spike (marks target Incident as OPEN / severity HIGH).
        - "pool_exhaustion": Triggers connection pool limits saturation.
        """
        logger.warning(f"[CHAOS INJECTION] Injecting fault '{failure_type}' targeting '{target_id}'...")

        event = {
            "timestamp": time.time(),
            "action": "inject_fault",
            "failure_type": failure_type,
            "target": target_id,
            "status": "active"
        }

        # Modify Twin state
        if self.twin_client:
            self.twin_client.upsert_incident(
                incident_id=target_id,
                title=f"Chaos Injected: {failure_type}",
                description=f"Automated chaos engineering test: {failure_type} active.",
                status="OPEN",
                severity="HIGH"
            )

        if self.kg:
            # Sync to local KG node
            self.kg._nodes[target_id] = {
                "type": "Incident",
                "id": target_id,
                "description": f"Chaos Injected: {failure_type}",
                "status": "OPEN",
                "severity": "HIGH"
            }

        self.audit_log.append(event)
        return event

    def run_self_healing_loop(self, target_id: str) -> Dict[str, Any]:
        """
        Autonomous self-healing routine:
        1. Checks if incident status is OPEN.
        2. Queries the Knowledge Graph for mitigation actions.
        3. Executes the highest-scoring mitigation (marks incident RESOLVED).
        4. Logs the healing run details.
        """
        logger.info(f"[SELF-HEALING] Starting recovery checks for target '{target_id}'...")

        # 1. Detect target status
        target_incident = None
        if self.kg:
            target_incident = self.kg._nodes.get(target_id)
        
        status = target_incident.get("status") if target_incident else "UNKNOWN"

        if status != "OPEN":
            logger.info(f"[SELF-HEALING] Target {target_id} is nominal (status: {status}). No action required.")
            return {"status": "skipped", "reason": "nominal"}

        # 2. Query KG mitigations
        mitigations = []
        if self.kg:
            mitigations = self.kg.get_mitigations(target_id)

        if not mitigations:
            logger.error(f"[SELF-HEALING] No mitigations configured for incident {target_id} in knowledge graph!")
            return {"status": "failed", "reason": "no_mitigations"}

        # 3. Choose and execute mitigation
        best_mit = max(mitigations, key=lambda m: m.get("effectiveness", 0.0))
        chosen_action = best_mit.get("action")

        logger.info(f"[SELF-HEALING] Selected mitigation action: '{chosen_action}' (Effectiveness: {best_mit.get('effectiveness'):.0%})")

        # Simulate execution
        if self.twin_client:
            self.twin_client.upsert_incident(
                incident_id=target_id,
                title=target_incident.get("name", "Chaos"),
                description="Self-healing completed successfully.",
                status="RESOLVED",
                severity="LOW"
            )

        if self.kg:
            self.kg._nodes[target_id]["status"] = "RESOLVED"

        heal_entry = {
            "timestamp": time.time(),
            "action": "execute_self_healing",
            "target": target_id,
            "mitigation_applied": chosen_action,
            "effectiveness": best_mit.get("effectiveness"),
            "status": "success"
        }
        self.audit_log.append(heal_entry)

        # Save audit logs
        filepath = os.path.join(os.getcwd(), CHAOS_AUDIT_FILE)
        with open(filepath, "w") as f:
            json.dump(self.audit_log, f, indent=2)

        return heal_entry
