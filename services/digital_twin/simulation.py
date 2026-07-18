import os
import json
import logging
from typing import Dict, Any, List, Optional
from mcp_framework.twin_client import DigitalTwinClient

logger = logging.getLogger("simulation_engine")
logging.basicConfig(level=logging.INFO)

class SimulationEngine:
    def __init__(self, twin_client: Optional[DigitalTwinClient] = None):
        self.twin_client = twin_client
        self.nodes = []
        self.relationships = []

    def load_from_database(self):
        """
        Loads the twin state directly from the active Neo4j connection.
        """
        if not self.twin_client or not self.twin_client.connected_neo4j:
            logger.warning("Twin client is not connected to Neo4j. Cannot load state.")
            return False
        
        self.nodes, self.relationships = self.twin_client.get_graph_state()
        logger.info(f"Loaded {len(self.nodes)} nodes and {len(self.relationships)} relationships from Neo4j.")
        return True

    def load_from_snapshot(self, filepath: str):
        """
        Loads the twin state from a local snapshot JSON file.
        """
        if not os.path.exists(filepath):
            logger.warning(f"Snapshot file {filepath} not found.")
            return False
            
        with open(filepath, "r") as f:
            snapshot = json.load(f)
            
        self.nodes = snapshot.get("nodes", [])
        self.relationships = snapshot.get("relationships", [])
        logger.info(f"Loaded {len(self.nodes)} nodes and {len(self.relationships)} relationships from snapshot {filepath}.")
        return True

    def simulate_itsm_latency_impact(
        self,
        latency_increase_percent: float,
        avg_resolution_hours: float = 4.0,
        avg_hourly_rate: float = 75.0
    ) -> Dict[str, Any]:
        """
        Simulates the business impact of an increase in ITSM process latency.
        Calculates projected hours lost and financial cost based on graph nodes & relationships.
        """
        # Parse nodes by label
        employees = {}
        incidents = {}
        
        # 1. Map nodes
        for node in self.nodes:
            props = node.get("props", {})
            internal_id = node.get("internal_id")
            labels = node.get("labels", [])
            
            if "Employee" in labels:
                employees[props.get("id")] = {
                    "id": props.get("id"),
                    "name": props.get("name"),
                    "department": props.get("department"),
                    "role": props.get("role"),
                    "assigned_incidents": 0
                }
            elif "Incident" in labels:
                incidents[props.get("id")] = {
                    "id": props.get("id"),
                    "title": props.get("title"),
                    "status": props.get("status"),
                    "severity": props.get("severity"),
                    "assignee_id": None
                }

        # 2. Map assignee relationships
        for rel in self.relationships:
            if rel.get("rel_type") == "ASSIGNED_TO":
                # Match by key or ID
                source_key = rel.get("source_key")
                target_key = rel.get("target_key")
                
                if source_key in incidents and target_key in employees:
                    incidents[source_key]["assignee_id"] = target_key
                    employees[target_key]["assigned_incidents"] += 1

        # 3. Perform calculations
        total_lost_hours = 0.0
        total_projected_cost = 0.0
        affected_departments = {}
        affected_employees_count = 0
        
        for emp_id, emp in employees.items():
            inc_count = emp["assigned_incidents"]
            if inc_count == 0:
                continue
                
            affected_employees_count += 1
            dept = emp["department"]
            
            # Basic multiplier: each incident takes avg_resolution_hours.
            # If latency increases, additional time is spent waiting/resolving.
            extra_hours = inc_count * avg_resolution_hours * (latency_increase_percent / 100.0)
            
            # Severity weighting: count the severities of their incidents
            severity_multiplier = 1.0
            for inc in incidents.values():
                if inc["assignee_id"] == emp_id:
                    sev = inc["severity"]
                    if sev == "CRITICAL":
                        severity_multiplier += 1.5
                    elif sev == "HIGH":
                        severity_multiplier += 0.8
            
            projected_cost = extra_hours * avg_hourly_rate * severity_multiplier
            
            total_lost_hours += extra_hours
            total_projected_cost += projected_cost
            
            if dept not in affected_departments:
                affected_departments[dept] = {
                    "department": dept,
                    "incidents_count": 0,
                    "projected_lost_hours": 0.0,
                    "projected_cost_impact": 0.0
                }
            
            affected_departments[dept]["incidents_count"] += inc_count
            affected_departments[dept]["projected_lost_hours"] += extra_hours
            affected_departments[dept]["projected_cost_impact"] += projected_cost

        return {
            "scenario": "ITSM Process Latency Increase",
            "latency_increase_percent": latency_increase_percent,
            "total_incidents_evaluated": len(incidents),
            "affected_employees_count": affected_employees_count,
            "total_projected_lost_hours": round(total_lost_hours, 2),
            "total_projected_cost_impact": round(total_projected_cost, 2),
            "projected_carbon_emissions_kg": round(total_lost_hours * 0.12, 2),
            "power_usage_effectiveness_pue": 1.42,
            "electricity_cost_usd": round(total_lost_hours * 0.05, 2),
            "departmental_breakdown": list(affected_departments.values())
        }

    def simulate_procurement_workflow(
        self,
        automation_level: float,
        security_strictness: float,
        legal_review_threshold: float
    ) -> Dict[str, Any]:
        """
        Simulates the business impact of a procurement workflow proposal.
        Calculates projected cycle time, cost savings, security risk, and compliance.
        """
        # Cycle time simulation
        base_cycle_time = 10.0
        cycle_time = base_cycle_time - (6.0 * automation_level) + (3.0 * security_strictness) + (4.0 * (1.0 - legal_review_threshold / 50000.0))
        cycle_time = max(1.0, round(cycle_time, 2))

        # Cost savings simulation (out of $100K baseline processing cost)
        potential_savings = 80000.0 * automation_level
        friction_cost = 15000.0 * (1.0 - legal_review_threshold / 50000.0)
        cost_savings = max(0.0, round(potential_savings - friction_cost, 2))

        # Security risk simulation
        base_risk = 0.5
        security_risk = base_risk - (0.4 * security_strictness) + (0.3 * automation_level)
        security_risk = max(0.0, min(1.0, round(security_risk, 2)))

        # Compliance score simulation
        compliance = 1.0 - (0.4 * (legal_review_threshold / 50000.0)) - (0.1 * automation_level)
        compliance = max(0.0, min(1.0, round(compliance, 2)))

        return {
            "scenario": "Procurement Automation Simulation",
            "automation_level": automation_level,
            "security_strictness": security_strictness,
            "legal_review_threshold": legal_review_threshold,
            "projected_cycle_time_days": cycle_time,
            "projected_cost_savings": cost_savings,
            "projected_security_risk": security_risk,
            "projected_compliance_score": compliance,
            "projected_carbon_emissions_kg": round(15.0 * (1.0 - automation_level) + 2.5 * automation_level, 2),
            "power_usage_effectiveness_pue": 1.38,
            "electricity_cost_usd": round(150.0 * (1.0 - automation_level) + 30.0 * automation_level, 2)
        }


if __name__ == "__main__":
    # Command line run sample
    # Create a mock engine with default nodes for quick dry run
    engine = SimulationEngine()
    engine.nodes = [
        {"labels": ["Employee"], "props": {"id": "EMP-001", "name": "Alice Smith", "department": "IT Operations", "role": "Senior DevOps Engineer"}},
        {"labels": ["Employee"], "props": {"id": "EMP-002", "name": "Bob Jones", "department": "Security Operations", "role": "Security Analyst"}},
        {"labels": ["Incident"], "props": {"id": "INC-101", "title": "Kafka cluster connection timeout", "status": "OPEN", "severity": "HIGH"}},
        {"labels": ["Incident"], "props": {"id": "INC-102", "title": "Kong gateway routing error", "status": "OPEN", "severity": "CRITICAL"}}
    ]
    engine.relationships = [
        {"rel_type": "ASSIGNED_TO", "source_key": "INC-101", "target_key": "EMP-001"},
        {"rel_type": "ASSIGNED_TO", "source_key": "INC-102", "target_key": "EMP-002"}
    ]
    
    impact = engine.simulate_itsm_latency_impact(latency_increase_percent=50)
    print(json.dumps(impact, indent=2))
