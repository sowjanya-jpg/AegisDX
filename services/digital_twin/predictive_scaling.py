"""
AegisDX Predictive Scaling Engine.

Evaluates digital twin forecasts to proactively generate Horizontal Pod
Autoscaler (HPA) scaling rules and replicas configuration.
Architecture: §4 Module 5.
"""
import os
import json
import logging
from typing import Dict, Any, Optional
from services.digital_twin.simulation import SimulationEngine

logger = logging.getLogger("predictive_scaling")


class PredictiveScalingEngine:
    def __init__(self, simulation_engine: Optional[SimulationEngine] = None):
        self.sim = simulation_engine or SimulationEngine()

    def generate_scaling_recommendation(self, predicted_latency_increase: float) -> Dict[str, Any]:
        """
        Evaluate predicted latency metrics and forecast the needed scaling capacity.
        - Calculates target replica count.
        - Calculates CPU / Memory limit suggestions.
        - Generates standard K8s HPA patch configurations.
        """
        # Run simulation to see baseline impact
        sim_result = self.sim.simulate_itsm_latency_impact(
            latency_increase_percent=predicted_latency_increase,
            avg_resolution_hours=4.0
        )

        cost_impact = sim_result.get("total_projected_cost_impact", 0.0)
        lost_hours = sim_result.get("total_projected_lost_hours", 0.0)

        # Proactive scaling calculation: scale up if latency or cost impact is high
        if cost_impact > 500.0 or predicted_latency_increase > 50.0:
            target_replicas = int(max(3, min(15, predicted_latency_increase / 10.0)))
            cpu_threshold = 60  # Scale aggressively at lower cpu usage
            policy = "AggressiveScaleUp"
        elif cost_impact > 200.0:
            target_replicas = int(max(2, min(8, predicted_latency_increase / 15.0)))
            cpu_threshold = 70
            policy = "StandardScaleUp"
        else:
            target_replicas = 2
            cpu_threshold = 80
            policy = "ScaleDownOrMaintain"

        manifest = {
            "apiVersion": "autoscaling/v2",
            "kind": "HorizontalPodAutoscaler",
            "metadata": {
                "name": "aegisdx-connector-hpa",
                "namespace": "aegisdx"
            },
            "spec": {
                "minReplicas": 2,
                "maxReplicas": 20,
                "targetReplicas": target_replicas,
                "metrics": [
                    {
                        "type": "Resource",
                        "resource": {
                            "name": "cpu",
                            "target": {
                                "type": "Utilization",
                                "averageUtilization": cpu_threshold
                            }
                        }
                    }
                ]
            },
            "status": {
                "scalingPolicyApplied": policy,
                "forecastedCostMitigated": cost_impact,
                "forecastedLostHoursMitigated": lost_hours
            }
        }

        # Write patch file
        filepath = os.path.join(os.getcwd(), "predictive_hpa_config.json")
        with open(filepath, "w") as f:
            json.dump(manifest, f, indent=2)

        logger.info(f"Generated predictive scaling configuration in {filepath}. Policy: {policy}, Replicas: {target_replicas}")
        return manifest
