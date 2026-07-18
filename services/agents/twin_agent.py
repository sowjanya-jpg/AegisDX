"""
AegisDX Twin Agent — Data/Digital Twin Specialist.

Runs simulation queries against the Digital Twin and interprets projected impact.
"""
import time
import logging
from typing import Optional
from services.agents.agent_types import (
    AgentOutput, Finding, Recommendation, SourceReference, TaskType
)
from mcp_framework.llm_provider import BaseLLM, get_llm
from services.digital_twin.simulation import SimulationEngine

logger = logging.getLogger("twin_agent")


class TwinAgent:
    def __init__(self, llm: Optional[BaseLLM] = None, simulation_engine: Optional[SimulationEngine] = None):
        self.llm = llm or get_llm()
        self.simulation_engine = simulation_engine or self._default_engine()
        self.name = "twin_agent"

    def _default_engine(self) -> SimulationEngine:
        """Create a simulation engine with mock data for offline operation."""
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
        return engine

    async def execute(self, task_id: str, description: str, parameters: dict = None) -> AgentOutput:
        """
        Execute a twin simulation task.
        1. Parse desired simulation parameters from the description.
        2. Run the simulation engine.
        3. Use LLM to interpret results into actionable insights.
        4. Return structured AgentOutput.
        """
        start_time = time.time()
        parameters = parameters or {}

        # --- Step 1: Extract simulation parameters ---
        latency_increase = parameters.get("latency_increase_percent", 30.0)

        # Try to extract a number from the description
        import re
        match = re.search(r'(\d+)%', description)
        if match:
            latency_increase = float(match.group(1))

        # --- Step 2: Run simulation ---
        sim_result = self.simulation_engine.simulate_itsm_latency_impact(
            latency_increase_percent=latency_increase,
            avg_resolution_hours=4.0,
            avg_hourly_rate=75.0
        )

        # --- Step 3: LLM interpretation ---
        sim_summary = (
            f"Simulation: {sim_result['scenario']}\n"
            f"Latency increase: {sim_result['latency_increase_percent']}%\n"
            f"Total incidents evaluated: {sim_result['total_incidents_evaluated']}\n"
            f"Affected employees: {sim_result['affected_employees_count']}\n"
            f"Projected lost hours: {sim_result['total_projected_lost_hours']}\n"
            f"Projected cost impact: ${sim_result['total_projected_cost_impact']}\n"
            f"Departmental breakdown:\n"
        )
        for dept in sim_result.get("departmental_breakdown", []):
            sim_summary += f"  - {dept['department']}: {dept['projected_lost_hours']}h lost, ${dept['projected_cost_impact']} cost\n"

        prompt = (
            f"You are a digital twin simulation analyst. Interpret the following simulation results "
            f"and provide actionable recommendations.\n\n"
            f"User Request: {description}\n\n"
            f"Simulation Results:\n{sim_summary}\n"
            f"Provide your interpretation and specific recommendations."
        )

        llm_response = await self.llm.generate(
            prompt,
            system_prompt="You are an enterprise simulation analyst specializing in IT operations impact assessment."
        )

        # --- Step 4: Build structured output ---
        findings = [
            Finding(
                title=f"Simulation: {sim_result['scenario']}",
                description=f"A {latency_increase}% latency increase would result in {sim_result['total_projected_lost_hours']} "
                            f"additional hours lost and ${sim_result['total_projected_cost_impact']} in projected costs.",
                severity="HIGH" if sim_result["total_projected_cost_impact"] > 500 else "MEDIUM",
                confidence=0.90,
                sources=[SourceReference(
                    agent=self.name,
                    tool="simulate_itsm_latency_impact",
                    detail=f"Simulation with {latency_increase}% latency increase"
                )]
            )
        ]

        for dept in sim_result.get("departmental_breakdown", []):
            findings.append(Finding(
                title=f"Department Impact: {dept['department']}",
                description=f"{dept['incidents_count']} incidents, {dept['projected_lost_hours']}h projected lost, "
                            f"${dept['projected_cost_impact']} projected cost.",
                severity="HIGH" if dept["projected_cost_impact"] > 300 else "MEDIUM",
                confidence=0.88,
                sources=[SourceReference(
                    agent=self.name,
                    tool="simulate_itsm_latency_impact",
                    detail=f"Departmental breakdown for {dept['department']}"
                )]
            ))

        # LLM interpretation finding
        findings.append(Finding(
            title="Simulation Interpretation",
            description=llm_response,
            confidence=0.78,
            sources=[SourceReference(
                agent=self.name,
                tool="llm_analysis",
                detail="LLM-generated interpretation of simulation results"
            )]
        ))

        recommendations = [
            Recommendation(
                action="Prioritize latency reduction in ITSM processing pipeline",
                priority="HIGH",
                rationale=f"Simulation shows ${sim_result['total_projected_cost_impact']} cost impact from {latency_increase}% latency increase",
                sources=[SourceReference(agent=self.name, tool="simulate_itsm_latency_impact", detail="Cost impact projection")]
            ),
            Recommendation(
                action=f"Focus mitigation on {'Security Operations' if any(d['projected_cost_impact'] > 300 for d in sim_result.get('departmental_breakdown', [])) else 'IT Operations'}",
                priority="HIGH",
                rationale="Department with highest projected cost impact should be prioritized",
                sources=[SourceReference(agent=self.name, tool="simulate_itsm_latency_impact", detail="Departmental breakdown")]
            )
        ]

        elapsed = (time.time() - start_time) * 1000

        return AgentOutput(
            agent_name=self.name,
            task_id=task_id,
            task_type=TaskType.TWIN_SIMULATION,
            findings=findings,
            recommendations=recommendations,
            raw_response=llm_response,
            metadata={
                "simulation_params": {"latency_increase_percent": latency_increase},
                "simulation_result": sim_result
            },
            execution_time_ms=round(elapsed, 2)
        )
