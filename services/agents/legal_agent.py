"""
AegisDX Legal Agent — Swarm Specialist.

Evaluates procurement automation proposals from a regulatory risk and liability perspective.
"""
import time
import logging
from typing import Optional, Dict, Any
from services.agents.agent_types import AgentOutput, Finding, Recommendation, SourceReference, TaskType
from mcp_framework.llm_provider import BaseLLM, get_llm

logger = logging.getLogger("legal_agent")


class LegalAgent:
    def __init__(self, llm: Optional[BaseLLM] = None):
        self.llm = llm or get_llm()
        self.name = "legal_agent"

    def calculate_utility(self, parameters: Dict[str, Any]) -> float:
        """
        Calculate utility score (0.0 to 1.0) based on legal compliance criteria:
        - Low legal thresholds are favored (ensures human legal review for smaller contract sizes).
        - High automation levels without gates are penalized (increases regulatory liability risk).
        """
        automation = parameters.get("automation_level", 0.5)
        # Normalize legal threshold relative to a baseline maximum threshold of $50,000
        legal_threshold = min(parameters.get("legal_review_threshold", 10000.0), 50000.0)
        threshold_score = legal_threshold / 50000.0

        # Weighted formula prioritizing human oversight of contracts
        utility = (0.7 * (1.0 - threshold_score)) + (0.3 * (1.0 - automation))
        return round(max(0.0, min(1.0, utility)), 2)

    async def execute(self, task_id: str, description: str, parameters: dict = None) -> AgentOutput:
        start_time = time.time()
        parameters = parameters or {}
        utility = self.calculate_utility(parameters)

        prompt = (
            f"You are the Legal Agent in a procurement optimization swarm.\n"
            f"Evaluate this proposal: {description}\n"
            f"Parameters: {parameters}\n"
            f"Your utility score for this configuration is: {utility:.2f}\n"
            f"Propose legal risk findings and recommendations."
        )

        llm_response = await self.llm.generate(prompt)

        findings = [
            Finding(
                title="Legal Utility Score",
                description=f"Determined utility score of {utility:.2f} based on contract liability criteria.",
                confidence=0.95,
                sources=[SourceReference(agent=self.name, tool="utility_calc", detail=f"Params: {parameters}")]
            ),
            Finding(
                title="Legal Risk Assessment",
                description=llm_response,
                confidence=0.90,
                sources=[SourceReference(agent=self.name, tool="llm_eval", detail="Legal critique")]
            )
        ]

        recommendations = [
            Recommendation(
                action="Lower legal review threshold to $5,000 to catch medium-risk contracts",
                priority="HIGH" if parameters.get("legal_review_threshold", 10000.0) > 10000.0 else "MEDIUM",
                rationale="Excessively high approval thresholds bypass legal review of binding contracts.",
                sources=[SourceReference(agent=self.name, tool="llm_eval", detail="Liability mitigation")]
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
