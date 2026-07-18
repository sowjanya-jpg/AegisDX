"""
AegisDX Finance Agent — Swarm Specialist.

Evaluates procurement automation proposals from a financial and cost-savings perspective.
"""
import time
import logging
from typing import Optional, Dict, Any
from services.agents.agent_types import AgentOutput, Finding, Recommendation, SourceReference, TaskType
from mcp_framework.llm_provider import BaseLLM, get_llm

logger = logging.getLogger("finance_agent")


class FinanceAgent:
    def __init__(self, llm: Optional[BaseLLM] = None):
        self.llm = llm or get_llm()
        self.name = "finance_agent"

    def calculate_utility(self, parameters: Dict[str, Any]) -> float:
        """
        Calculate utility score (0.0 to 1.0) based on financial metrics:
        - High automation levels are favored (reduces operational processing cost).
        - Low security strictness is slightly favored (minimizes friction costs).
        - Higher human legal review thresholds are favored (reduces legal review overhead).
        """
        automation = parameters.get("automation_level", 0.5)
        security = parameters.get("security_strictness", 0.5)
        # Normalize legal threshold relative to a baseline maximum threshold of $50,000
        legal_threshold = min(parameters.get("legal_review_threshold", 10000.0), 50000.0)
        legal_score = legal_threshold / 50000.0

        # Weighted formula focusing heavily on automation cost savings
        utility = (0.7 * automation) + (0.1 * (1.0 - security)) + (0.2 * legal_score)
        return round(max(0.0, min(1.0, utility)), 2)

    async def execute(self, task_id: str, description: str, parameters: dict = None) -> AgentOutput:
        start_time = time.time()
        parameters = parameters or {}
        utility = self.calculate_utility(parameters)

        prompt = (
            f"You are the Finance Agent in a procurement optimization swarm.\n"
            f"Evaluate this proposal: {description}\n"
            f"Parameters: {parameters}\n"
            f"Your utility score for this configuration is: {utility:.2f}\n"
            f"Propose financial findings and recommendations."
        )

        llm_response = await self.llm.generate(prompt)

        findings = [
            Finding(
                title="Finance Utility Score",
                description=f"Determined utility score of {utility:.2f} based on cost-efficiency criteria.",
                confidence=0.95,
                sources=[SourceReference(agent=self.name, tool="utility_calc", detail=f"Params: {parameters}")]
            ),
            Finding(
                title="Financial Assessment",
                description=llm_response,
                confidence=0.88,
                sources=[SourceReference(agent=self.name, tool="llm_eval", detail="Finance critique")]
            )
        ]

        recommendations = [
            Recommendation(
                action="Increase automation level to at least 0.8 to maximize operational cost savings",
                priority="HIGH" if parameters.get("automation_level", 0.5) < 0.8 else "LOW",
                rationale="Lower automation levels incur manual processing overhead and transaction costs.",
                sources=[SourceReference(agent=self.name, tool="llm_eval", detail="Utility optimization")]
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
            metadata={"utility_score": utility, "parameters": parameters},
            execution_time_ms=round(elapsed, 2)
        )
