"""
AegisDX Procurement Swarm — Multi-Agent Debate and Negotiation Protocol.

Orchestrates the debate between Finance, Legal, Security, and Ops agents
to reach a consensus resolution on procurement automation proposals.
Architecture: §4 Module 2.
"""
import time
import logging
import numpy as np
from typing import Dict, Any, List, Optional, Tuple
from services.agents.agent_types import (
    AgentOutput, Finding, Recommendation, SourceReference, TaskType,
    ComposedResponse, ComposedSection, AuditEntry
)
from mcp_framework.llm_provider import BaseLLM, get_llm
from services.agents.finance_agent import FinanceAgent
from services.agents.legal_agent import LegalAgent
from services.agents.security_agent import SecurityAgent
from services.agents.ops_agent import OpsAgent

logger = logging.getLogger("procurement_swarm")


class ProcurementSwarm:
    def __init__(
        self,
        llm: Optional[BaseLLM] = None,
        finance_agent: Optional[FinanceAgent] = None,
        legal_agent: Optional[LegalAgent] = None,
        security_agent: Optional[SecurityAgent] = None,
        ops_agent: Optional[OpsAgent] = None,
    ):
        self.llm = llm or get_llm()
        self.finance = finance_agent or FinanceAgent(llm=self.llm)
        self.legal = legal_agent or LegalAgent(llm=self.llm)
        self.security = security_agent or SecurityAgent(llm=self.llm)
        self.ops = ops_agent or OpsAgent(llm=self.llm)

        self.agents = [self.finance, self.legal, self.security, self.ops]

    async def negotiate(
        self,
        proposal_description: str,
        initial_parameters: Optional[Dict[str, Any]] = None,
        max_rounds: int = 4,
        consensus_threshold: float = 0.15
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any]]:
        """
        Run the multi-agent debate loop to negotiate proposal parameters.
        Returns: (final_parameters, debate_history, final_status)
        """
        current_params = dict(initial_parameters or {
            "automation_level": 0.5,
            "security_strictness": 0.5,
            "legal_review_threshold": 25000.0
        })

        debate_history = []
        converged = False

        for round_idx in range(1, max_rounds + 1):
            round_data = {"round": round_idx, "parameters": dict(current_params), "agent_utilities": {}, "comments": {}}

            # 1. Collect utility scores from all agents
            scores = []
            for agent in self.agents:
                score = agent.calculate_utility(current_params)
                round_data["agent_utilities"][agent.name] = score
                scores.append(score)

            # 2. Check for consensus (standard deviation of utility scores)
            std_dev = float(np.std(scores))
            round_data["std_dev"] = round(std_dev, 3)

            if std_dev <= consensus_threshold:
                converged = True
                round_data["consensus_reached"] = True
                debate_history.append(round_data)
                logger.info(f"Consensus reached in round {round_idx} with std_dev {std_dev:.3f}")
                break

            # 3. Agents provide comments/critiques on the current parameter set
            agent_feedback = []
            for agent in self.agents:
                utility = round_data["agent_utilities"][agent.name]
                feedback = (
                    f"Agent {agent.name} utilities/scores: {utility:.2f}. "
                    f"Priorities: Finance wants high automation/low friction; Legal wants low threshold; Security wants strict gates; Ops wants high automation/low gates."
                )
                round_data["comments"][agent.name] = feedback
                agent_feedback.append(f"{agent.name} (Utility: {utility:.2f}): {feedback}")

            # 4. LLM acts as the Swarm Moderator to propose adjusted compromise parameters
            feedback_str = "\n".join(agent_feedback)
            prompt = (
                f"You are the Swarm Moderator for a procurement debate.\n"
                f"Proposal: {proposal_description}\n"
                f"Current Parameters: {current_params}\n"
                f"Current Agent Feedback:\n{feedback_str}\n\n"
                f"Adjust the parameters to find a compromise consensus. Respond with valid JSON only containing the fields:\n"
                f"  - automation_level (0.0 to 1.0)\n"
                f"  - security_strictness (0.0 to 1.0)\n"
                f"  - legal_review_threshold (float in range 5000.0 to 50000.0)\n"
                f"  - rationale (string explaining the compromise adjustments)"
            )

            # We use generate_structured to get parsed parameters
            compromise = await self.llm.generate_structured(
                prompt,
                system_prompt="You are a swarm coordinator balancing business, legal, security, and operations trade-offs."
            )

            # Update parameters for the next round
            current_params["automation_level"] = float(compromise.get("automation_level", current_params["automation_level"]))
            current_params["security_strictness"] = float(compromise.get("security_strictness", current_params["security_strictness"]))
            current_params["legal_review_threshold"] = float(compromise.get("legal_review_threshold", current_params["legal_review_threshold"]))
            round_data["moderator_rationale"] = compromise.get("rationale", "Compromise adjustment.")

            debate_history.append(round_data)

        # If we reached the end of rounds, finalize final scores
        final_scores = [agent.calculate_utility(current_params) for agent in self.agents]
        final_std = float(np.std(final_scores))

        final_status = {
            "converged": converged,
            "final_std_dev": round(final_std, 3),
            "rounds_run": len(debate_history),
            "final_utilities": {agent.name: agent.calculate_utility(current_params) for agent in self.agents}
        }

        return current_params, debate_history, final_status

    async def execute_swarm_task(self, task_id: str, description: str, parameters: dict = None) -> AgentOutput:
        """
        Runs the full negotiation swarm debate and builds a structured AgentOutput.
        """
        start_time = time.time()
        initial_params = parameters or {
            "automation_level": 0.5,
            "security_strictness": 0.5,
            "legal_review_threshold": 25000.0
        }

        final_params, history, status = await self.negotiate(description, initial_parameters=initial_params)

        # Generate findings for each round
        findings = []
        for i, round_data in enumerate(history):
            findings.append(Finding(
                title=f"Debate Round {round_data['round']}",
                description=f"Parameters: {round_data['parameters']} | Std Dev: {round_data['std_dev']}\n"
                            f"Utilities: {round_data['agent_utilities']}\n"
                            f"Moderator Rationale: {round_data.get('moderator_rationale', 'Final Consensus reached.')}",
                confidence=1.0 - round_data["std_dev"],
                sources=[SourceReference(agent="swarm_moderator", tool="debate_step", detail=f"Round {i+1}")]
            ))

        # Core swarming recommendation
        recommendations = [
            Recommendation(
                action=f"Deploy procurement automation with negotiated parameters: Automation={final_params['automation_level']:.2f}, Security={final_params['security_strictness']:.2f}, Legal Threshold=${final_params['legal_review_threshold']:.0f}",
                priority="HIGH",
                rationale="Negotiated consensus balancing cost-savings, regulatory risk compliance, and zero-trust controls.",
                sources=[SourceReference(agent="procurement_swarm", tool="negotiate", detail=str(status))]
            )
        ]

        elapsed = (time.time() - start_time) * 1000

        return AgentOutput(
            agent_name="procurement_swarm",
            task_id=task_id,
            task_type=TaskType.OPS_ANALYSIS,
            findings=findings,
            recommendations=recommendations,
            raw_response=f"Swarm debate finalized. Converged: {status['converged']}. Final parameters: {final_params}",
            metadata={"final_parameters": final_params, "negotiation_status": status, "debate_rounds": len(history)},
            execution_time_ms=round(elapsed, 2)
        )
