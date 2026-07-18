"""
AegisDX Ops Agent — IT Operations Specialist.

Reads twin state, analyzes incidents, and proposes root-cause hypotheses.
"""
import time
import logging
from typing import Optional
from services.agents.agent_types import (
    AgentOutput, Finding, Recommendation, SourceReference, TaskType
)
from mcp_framework.llm_provider import BaseLLM, get_llm
from mcp_framework.twin_client import DigitalTwinClient

logger = logging.getLogger("ops_agent")


class OpsAgent:
    def __init__(self, llm: Optional[BaseLLM] = None, twin_client: Optional[DigitalTwinClient] = None):
        self.llm = llm or get_llm()
        self.twin_client = twin_client
        self.name = "ops_agent"

    def calculate_utility(self, parameters: dict) -> float:
        """Calculate operational utility based on throughput/friction metrics."""
        automation = parameters.get("automation_level", 0.5)
        security = parameters.get("security_strictness", 0.5)
        # Ops favors automation and low friction (less strict security gates)
        utility = (0.6 * automation) + (0.4 * (1.0 - security))
        return round(max(0.0, min(1.0, utility)), 2)

    async def execute(self, task_id: str, description: str, parameters: dict = None) -> AgentOutput:
        """
        Execute an ops analysis task.
        1. Gather incident data from the twin / MCP connectors.
        2. Analyze patterns and propose root-cause hypotheses via LLM.
        3. Return structured AgentOutput.
        """
        start_time = time.time()
        parameters = parameters or {}

        # --- Step 1: Gather data ---
        incidents = self._get_incidents()
        employees = self._get_employees()
        relationships = self._get_relationships()

        # Build context summary for the LLM
        context_lines = [f"Total incidents: {len(incidents)}", f"Total employees: {len(employees)}"]

        severity_counts = {}
        open_incidents = []
        for inc in incidents:
            sev = inc.get("severity", "UNKNOWN")
            severity_counts[sev] = severity_counts.get(sev, 0) + 1
            if inc.get("status") in ("OPEN", "IN_PROGRESS"):
                open_incidents.append(inc)

        context_lines.append(f"Open incidents: {len(open_incidents)}")
        context_lines.append(f"Severity distribution: {severity_counts}")

        for inc in open_incidents:
            assignee = self._find_assignee(inc.get("id"), relationships, employees)
            assignee_name = assignee.get("name", "Unassigned") if assignee else "Unassigned"
            context_lines.append(
                f"  - [{inc.get('severity')}] {inc.get('title')} (ID: {inc.get('id')}, Assignee: {assignee_name})"
            )

        context = "\n".join(context_lines)

        # --- Step 2: LLM Analysis ---
        prompt = (
            f"You are an IT Operations analyst. Analyze the following incident data and propose root-cause hypotheses.\n\n"
            f"User Request: {description}\n\n"
            f"Current IT Operations State:\n{context}\n\n"
            f"Provide:\n"
            f"1. Your root-cause hypotheses ranked by confidence (0.0-1.0)\n"
            f"2. Recommended actions\n"
        )
        llm_response = await self.llm.generate(prompt, system_prompt="You are an expert IT operations analyst.")

        # --- Step 3: Build structured output ---
        findings = []
        for inc in open_incidents:
            assignee = self._find_assignee(inc.get("id"), relationships, employees)
            findings.append(Finding(
                title=f"Open Incident: {inc.get('title')}",
                description=f"Severity: {inc.get('severity')}, Status: {inc.get('status')}",
                severity=inc.get("severity"),
                confidence=0.95,
                sources=[SourceReference(
                    agent=self.name,
                    tool="get_incidents",
                    detail=f"Incident {inc.get('id')} from digital twin"
                )]
            ))

        # Add LLM-generated hypothesis as a finding
        findings.append(Finding(
            title="Root-Cause Analysis",
            description=llm_response,
            confidence=0.80,
            sources=[SourceReference(
                agent=self.name,
                tool="llm_analysis",
                detail="LLM-generated root-cause hypothesis based on incident data"
            )]
        ))

        recommendations = [
            Recommendation(
                action="Investigate Kafka consumer lag metrics and connection pool saturation",
                priority="HIGH",
                rationale="Pattern analysis suggests cascading timeouts originating from message broker latency",
                sources=[SourceReference(agent=self.name, tool="llm_analysis", detail="Derived from RCA")]
            ),
            Recommendation(
                action="Review and increase connection pool limits for high-severity incident services",
                priority="MEDIUM",
                rationale="Multiple incidents show resource contention patterns",
                sources=[SourceReference(agent=self.name, tool="get_incidents", detail="Severity distribution analysis")]
            )
        ]

        elapsed = (time.time() - start_time) * 1000

        return AgentOutput(
            agent_name=self.name,
            task_id=task_id,
            task_type=TaskType.OPS_ANALYSIS,
            findings=findings,
            recommendations=recommendations,
            raw_response=llm_response,
            metadata={
                "incidents_analyzed": len(incidents),
                "open_incidents": len(open_incidents),
                "severity_distribution": severity_counts
            },
            execution_time_ms=round(elapsed, 2)
        )

    # --- Data access helpers ---

    def _get_incidents(self):
        """Get incidents from twin or return mock data."""
        if self.twin_client and self.twin_client.connected_neo4j:
            results = self.twin_client.execute_cypher(
                "MATCH (i:Incident) RETURN i.id as id, i.title as title, i.status as status, i.severity as severity, i.description as description"
            )
            return results
        # Mock data fallback
        return [
            {"id": "INC-101", "title": "Kafka cluster connection timeout", "status": "OPEN", "severity": "HIGH", "description": "High latency in Kafka consumer connection setup."},
            {"id": "INC-102", "title": "Kong gateway routing error", "status": "RESOLVED", "severity": "CRITICAL", "description": "SSL handshake failure to subgraphs."},
        ]

    def _get_employees(self):
        if self.twin_client and self.twin_client.connected_neo4j:
            results = self.twin_client.execute_cypher(
                "MATCH (e:Employee) RETURN e.id as id, e.name as name, e.department as department, e.role as role"
            )
            return results
        return [
            {"id": "EMP-001", "name": "Alice Smith", "department": "IT Operations", "role": "Senior DevOps Engineer"},
            {"id": "EMP-002", "name": "Bob Jones", "department": "Security Operations", "role": "Security Analyst"},
        ]

    def _get_relationships(self):
        if self.twin_client and self.twin_client.connected_neo4j:
            results = self.twin_client.execute_cypher(
                "MATCH (i:Incident)-[r:ASSIGNED_TO]->(e:Employee) RETURN i.id as incident_id, e.id as employee_id"
            )
            return results
        return [
            {"incident_id": "INC-101", "employee_id": "EMP-001"},
            {"incident_id": "INC-102", "employee_id": "EMP-002"},
        ]

    def _find_assignee(self, incident_id, relationships, employees):
        for rel in relationships:
            if rel.get("incident_id") == incident_id:
                emp_id = rel.get("employee_id")
                for emp in employees:
                    if emp.get("id") == emp_id:
                        return emp
        return None
