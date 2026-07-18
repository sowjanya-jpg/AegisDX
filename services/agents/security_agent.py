"""
AegisDX Security Agent — Predictive Threat Detection and Remediator.

Parses behavioral event telemetry, calculates predictive threat anomaly scores,
and proposes proactive remediation actions.
Architecture: §4 Module 4.
"""
import time
import logging
from typing import Optional, List, Dict, Any, Tuple
from services.agents.agent_types import (
    AgentOutput, Finding, Recommendation, SourceReference, TaskType
)
from mcp_framework.llm_provider import BaseLLM, get_llm

logger = logging.getLogger("security_agent")


class SecurityAgent:
    def __init__(self, llm: Optional[BaseLLM] = None):
        self.llm = llm or get_llm()
        self.name = "security_agent"

    def calculate_threat_score(self, events: List[Dict[str, Any]]) -> Tuple[float, List[str]]:
        """
        Evaluate predictive threat score (0.0 to 100.0) from telemetry event streams:
        - Access Denied events (weight: +15.0 each)
        - Insider threat (Contractor attempting to access sensitive resource: +40.0)
        - High frequency API access (Rate limit exceeded: +30.0)
        - Privilege escalation patterns (Multiple unique denied resources: +45.0)
        """
        score = 0.0
        alerts = []

        denied_events = [e for e in events if e.get("status") == "denied"]
        score += len(denied_events) * 15.0
        if denied_events:
            alerts.append(f"Detected {len(denied_events)} authorization policy violation(s)")

        # Check insider threats (e.g., Contractor accessing billing)
        for event in events:
            if event.get("role") == "Contractor" and event.get("resource") == "billing":
                score += 40.0
                alerts.append("Unauthorized sensitive resource access attempt by Contractor (billing)")
                break

        # Check high-frequency queries / rate limiting
        rate_limits = [e for e in events if e.get("event_type") == "ApiRateLimitExceeded"]
        if rate_limits:
            score += 30.0
            alerts.append(f"Rate limiting activated: {len(rate_limits)} spike events detected")

        # Privilege escalation check (denied on multiple distinct resources)
        denied_resources = {e.get("resource") for e in denied_events if e.get("resource")}
        if len(denied_resources) >= 2:
            score += 45.0
            alerts.append(f"Privilege escalation pattern: User attempted distinct resources: {denied_resources}")

        return min(100.0, score), alerts

    def calculate_utility(self, parameters: Dict[str, Any]) -> float:
        """
        Calculate utility score (0.0 to 1.0) based on security risk criteria:
        - High security gate strictness is highly favored.
        - High automation without strict gates is heavily penalized.
        """
        automation = parameters.get("automation_level", 0.5)
        security = parameters.get("security_strictness", 0.5)

        # Weighted formula prioritizing security gates and zero-trust controls
        utility = (0.7 * security) + (0.3 * (1.0 - automation))
        return round(max(0.0, min(1.0, utility)), 2)

    async def execute(self, task_id: str, description: str, parameters: dict = None) -> AgentOutput:
        start_time = time.time()
        parameters = parameters or {}
        events = parameters.get("events", [])

        threat_score, alerts = self.calculate_threat_score(events)

        prompt = (
            f"You are the Security Agent for AegisDX.\n"
            f"Analyze this security threat assessment request: {description}\n"
            f"Active Anomaly Alerts: {alerts}\n"
            f"Calculated Threat Anomaly Score: {threat_score:.1f}/100.0\n"
            f"Formulate a security narrative and mitigation plan."
        )

        llm_response = await self.llm.generate(prompt)

        findings = [
            Finding(
                title="Security Threat Score",
                description=f"Determined security threat posture score of {threat_score:.1f}/100.0.",
                severity="CRITICAL" if threat_score > 70.0 else "HIGH" if threat_score > 40.0 else "MEDIUM",
                confidence=0.98,
                sources=[SourceReference(agent=self.name, tool="threat_scorer", detail=f"Evaluated {len(events)} telemetry events")]
            ),
            Finding(
                title="Threat Indicators",
                description="\n".join([f"- {a}" for a in alerts]) if alerts else "No anomalous threat indicators detected.",
                confidence=0.95,
                sources=[SourceReference(agent=self.name, tool="threat_scorer", detail="Anomaly analysis")]
            ),
            Finding(
                title="Security Assessment",
                description=llm_response,
                confidence=0.90,
                sources=[SourceReference(agent=self.name, tool="llm_eval", detail="SecureMind analysis")]
            )
        ]

        # Generate actionable zero-trust recommendations based on threat level
        recommendations = []
        if threat_score > 40.0:
            recommendations.append(Recommendation(
                action="Quarantine threat user token and block source IP address immediately",
                priority="CRITICAL" if threat_score > 70.0 else "HIGH",
                rationale=f"High threat score ({threat_score:.1f}) indicates active exploit or exfiltration attempt.",
                sources=[SourceReference(agent=self.name, tool="threat_scorer", detail="Mitigation trigger")]
            ))
        else:
            recommendations.append(Recommendation(
                action="Enable enhanced audit logging for source user account",
                priority="LOW",
                rationale="Routine low-risk validation check.",
                sources=[SourceReference(agent=self.name, tool="threat_scorer", detail="Mitigation trigger")]
            ))

        elapsed = (time.time() - start_time) * 1000

        return AgentOutput(
            agent_name=self.name,
            task_id=task_id,
            task_type=TaskType.SECURITY_SCAN,
            findings=findings,
            recommendations=recommendations,
            raw_response=llm_response,
            metadata={"threat_score": threat_score, "alerts": alerts, "events_processed": len(events)},
            execution_time_ms=round(elapsed, 2)
        )
