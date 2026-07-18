"""
AegisDX Evolution Agent — Continuous Self-Improvement.

Compares observed metrics against twin-projected baselines, executes sandboxed
remediation experiments in twin forks, and runs A/B verification harnesses.
Architecture: §4 Module 1.
"""
import copy
import logging
from typing import Dict, Any, List, Optional, Tuple
from mcp_framework.llm_provider import BaseLLM, get_llm
from services.digital_twin.simulation import SimulationEngine

logger = logging.getLogger("evolution_agent")


class EvolutionAgent:
    def __init__(self, llm: Optional[BaseLLM] = None, simulation_engine: Optional[SimulationEngine] = None):
        self.llm = llm or get_llm()
        self.sim = simulation_engine or SimulationEngine()
        self.proposals: List[Dict[str, Any]] = []

    def monitor_and_detect_divergences(
        self,
        observed_metrics: Dict[str, float],
        projected_baselines: Dict[str, float],
        threshold_multiplier: float = 1.5
    ) -> List[Dict[str, Any]]:
        """
        Task 10.1: Compare observed telemetry against twin-projected baselines.
        Flags any metrics exceeding threshold multipliers as candidate opportunities.
        """
        divergences = []

        for metric, observed_val in observed_metrics.items():
            baseline_val = projected_baselines.get(metric)
            if baseline_val is None or baseline_val <= 0:
                continue

            ratio = observed_val / baseline_val
            if ratio > threshold_multiplier:
                logger.warning(f"[EVOLUTION ALERT] Metric '{metric}' diverged: Observed={observed_val}, Projected={baseline_val} (Ratio={ratio:.2f})")
                divergences.append({
                    "metric": metric,
                    "observed": observed_val,
                    "projected": baseline_val,
                    "divergence_ratio": ratio,
                    "status": "candidate_improvement"
                })

        return divergences

    async def generate_improvement_diff(self, metric: str, prompt: str) -> Dict[str, Any]:
        """
        Task 10.2: Generate candidate workflow / parameter changes.
        """
        llm_prompt = (
            f"You are the AegisDX Evolution Agent.\n"
            f"Observed performance degradation in metric: '{metric}'.\n"
            f"Root cause context: '{prompt}'\n"
            f"Propose parameter optimizations for our workflow. Output JSON containing fields:\n"
            f"  - automation_level (float)\n"
            f"  - security_strictness (float)\n"
            f"  - legal_review_threshold (float)"
        )

        proposal = await self.llm.generate_structured(
            llm_prompt,
            system_prompt="You are an AI evolution analyst generating optimized system configurations."
        )

        proposal_entry = {
            "metric": metric,
            "proposed_changes": {
                "automation_level": float(proposal.get("automation_level", 0.8)),
                "security_strictness": float(proposal.get("security_strictness", 0.6)),
                "legal_review_threshold": float(proposal.get("legal_review_threshold", 15000.0))
            },
            "rationale": proposal.get("rationale", f"Auto-tuning for {metric} optimization.")
        }
        self.proposals.append(proposal_entry)
        return proposal_entry

    def run_sandboxed_twin_fork(self, proposed_changes: Dict[str, Any]) -> Dict[str, Any]:
        """
        Task 10.2: Execute changes in a sandboxed duplicate twin fork.
        """
        # Create isolated in-memory copy of SimulationEngine
        sandboxed_sim = copy.deepcopy(self.sim)

        # Run simulated outcomes
        result = sandboxed_sim.simulate_procurement_workflow(
            automation_level=proposed_changes["automation_level"],
            security_strictness=proposed_changes["security_strictness"],
            legal_review_threshold=proposed_changes["legal_review_threshold"]
        )

        logger.info(f"[EVOLUTION SANDBOX] Simulated sandbox outcomes: {result}")
        return result

    def run_ab_experiment_harness(
        self,
        baseline_params: Dict[str, Any],
        candidate_params: Dict[str, Any],
        traffic_split: float = 0.1
    ) -> Tuple[Dict[str, Any], bool]:
        """
        Task 10.3: Route traffic through proposed change fork and baseline.
        Compare performance outcome metrics.
        Returns: (metrics_comparison, promote_recommendation)
        """
        # 1. Run baseline simulation (A)
        result_a = self.sim.simulate_procurement_workflow(
            automation_level=baseline_params["automation_level"],
            security_strictness=baseline_params["security_strictness"],
            legal_review_threshold=baseline_params["legal_review_threshold"]
        )

        # 2. Run candidate simulation (B)
        result_b = self.run_sandboxed_twin_fork(candidate_params)

        # Compare metrics: check cost savings vs security risk
        savings_diff = result_b["projected_cost_savings"] - result_a["projected_cost_savings"]
        cycle_time_diff = result_b["projected_cycle_time_days"] - result_a["projected_cycle_time_days"]
        security_risk_diff = result_b["projected_security_risk"] - result_a["projected_security_risk"]
        compliance_diff = result_b["projected_compliance_score"] - result_a["projected_compliance_score"]

        # Promotion logic: promote if cost savings are higher, cycle time is faster,
        # and security risk has NOT increased dramatically (> +0.1)
        promote = False
        if savings_diff > 0.0 and cycle_time_diff <= 0.0 and security_risk_diff <= 0.1 and compliance_diff >= -0.05:
            promote = True

        comparison = {
            "traffic_split_percent": traffic_split * 100,
            "baseline_outcomes": result_a,
            "candidate_outcomes": result_b,
            "variance": {
                "cost_savings_delta": round(savings_diff, 2),
                "cycle_time_days_delta": round(cycle_time_diff, 2),
                "security_risk_delta": round(security_risk_diff, 2),
                "compliance_score_delta": round(compliance_diff, 2)
            }
        }

        logger.info(f"[EVOLUTION A/B HARNESS] Experiment complete. Recommend Promotion: {promote}")
        return comparison, promote

    def apply_reversion_rollback(
        self,
        current_config: Dict[str, Any],
        original_snapshot: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Task 10.4: Safe rollback mechanism.
        Restores parameters to their exact initial state.
        """
        logger.warning("[EVOLUTION ROLLBACK] Reverting configurations to original snapshot...")
        for key, val in original_snapshot.items():
            current_config[key] = val
        return current_config
