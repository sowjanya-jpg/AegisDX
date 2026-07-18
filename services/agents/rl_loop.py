"""
AegisDX Reinforcement Learning Loop.

Uses simulated outcomes from the digital twin to update the swarm policy
over multiple training epochs. Logs all simulated trials for later audit.
Architecture: §4 Module 2.
"""
import os
import json
import logging
import random
from typing import Dict, Any, List, Tuple, Optional
from services.digital_twin.simulation import SimulationEngine

logger = logging.getLogger("rl_loop")
AUDIT_FILE = "procurement_rl_audit.json"


class ProcurementRLLoop:
    def __init__(self, simulation_engine: Optional[SimulationEngine] = None):
        self.sim = simulation_engine or SimulationEngine()
        # Initialize policy weights (automation, security strictness, legal threshold scale)
        self.policy = {
            "automation_level": 0.5,
            "security_strictness": 0.5,
            "legal_review_threshold": 25000.0
        }
        self.learning_rate = 0.1
        self.trials_log: List[Dict[str, Any]] = []

    def calculate_reward(self, sim_result: Dict[str, Any]) -> float:
        """
        Calculates a scalar reward combining multiple conflicting optimization goals:
        - Higher cost savings is rewarded (weight: 0.4)
        - Lower cycle time is rewarded (weight: 0.3)
        - Lower security risk is rewarded (weight: 0.2)
        - Higher compliance score is rewarded (weight: 0.1)
        """
        savings = sim_result["projected_cost_savings"] / 80000.0  # Normalized (max savings is 80k)
        cycle_time_efficiency = (10.0 - sim_result["projected_cycle_time_days"]) / 9.0  # Max efficiency at 1.0 day
        security_safety = 1.0 - sim_result["projected_security_risk"]
        compliance = sim_result["projected_compliance_score"]

        reward = (0.4 * savings) + (0.3 * cycle_time_efficiency) + (0.2 * security_safety) + (0.1 * compliance)
        return round(reward, 4)

    def train_epoch(self) -> Tuple[Dict[str, Any], float]:
        """
        Executes a single policy gradient exploration/exploitation step:
        1. Explores a candidate parameter set around the current policy.
        2. Simulates outcomes on the Digital Twin.
        3. Evaluates reward.
        4. Performs a policy update step (gradient ascent).
        """
        # Explore: add Gaussian-like random exploration noise
        explore_auto = max(0.0, min(1.0, self.policy["automation_level"] + random.uniform(-0.1, 0.1)))
        explore_sec = max(0.0, min(1.0, self.policy["security_strictness"] + random.uniform(-0.1, 0.1)))
        explore_legal = max(5000.0, min(50000.0, self.policy["legal_review_threshold"] + random.uniform(-5000.0, 5000.0)))

        # Simulate
        result = self.sim.simulate_procurement_workflow(explore_auto, explore_sec, explore_legal)
        reward = self.calculate_reward(result)

        # Baseline evaluation (current policy reward)
        baseline_result = self.sim.simulate_procurement_workflow(
            self.policy["automation_level"],
            self.policy["security_strictness"],
            self.policy["legal_review_threshold"]
        )
        baseline_reward = self.calculate_reward(baseline_result)

        # Policy update step (hill-climbing policy update)
        advantage = reward - baseline_reward
        if advantage > 0:
            # Shift policy toward the explored parameters
            self.policy["automation_level"] = round(
                self.policy["automation_level"] + self.learning_rate * advantage * (explore_auto - self.policy["automation_level"]),
                4
            )
            self.policy["security_strictness"] = round(
                self.policy["security_strictness"] + self.learning_rate * advantage * (explore_sec - self.policy["security_strictness"]),
                4
            )
            self.policy["legal_review_threshold"] = round(
                self.policy["legal_review_threshold"] + self.learning_rate * advantage * (explore_legal - self.policy["legal_review_threshold"]),
                2
            )

        trial_entry = {
            "epoch": len(self.trials_log) + 1,
            "parameters_tested": {
                "automation_level": explore_auto,
                "security_strictness": explore_sec,
                "legal_review_threshold": explore_legal
            },
            "simulation_outcomes": result,
            "reward_evaluated": reward,
            "updated_policy": dict(self.policy)
        }
        self.trials_log.append(trial_entry)
        return trial_entry, reward

    def train(self, num_epochs: int = 20) -> List[Dict[str, Any]]:
        """Run training over multiple epochs and save audit logs."""
        for _ in range(num_epochs):
            self.train_epoch()

        # Save to local audit file
        filepath = os.path.join(os.getcwd(), AUDIT_FILE)
        with open(filepath, "w") as f:
            json.dump(self.trials_log, f, indent=2)

        logger.info(f"Training finalized. Logged {len(self.trials_log)} trials to {filepath}.")
        return self.trials_log
