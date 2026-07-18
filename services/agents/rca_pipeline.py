"""
AegisDX Root-Cause Analysis (RCA) and Runbook Compiler.

Combines OpsAgent incident listings and symbolic causal reasoning chains
to automatically generate and index operational remediation runbooks.
Architecture: §4 Module 5.
"""
import os
import time
import logging
import hashlib
from typing import Dict, Any, Optional, List
from services.agents.ops_agent import OpsAgent
from services.knowledge_graph.symbolic_reasoning import SymbolicReasoningEngine
from mcp_framework.twin_client import DigitalTwinClient, get_mock_embedding

logger = logging.getLogger("rca_pipeline")
RUNBOOKS_DIR = "runbooks"


class RcaRunbookCompiler:
    def __init__(
        self,
        ops_agent: Optional[OpsAgent] = None,
        reasoning_engine: Optional[SymbolicReasoningEngine] = None,
        twin_client: Optional[DigitalTwinClient] = None
    ):
        self.ops_agent = ops_agent or OpsAgent()
        self.reasoning = reasoning_engine or SymbolicReasoningEngine()
        self.twin_client = twin_client

    async def compile_runbook(self, incident_id: str) -> str:
        """
        Executes the RCA pipeline for a specific incident:
        1. Queries OpsAgent for incident findings.
        2. Queries SymbolicReasoningEngine for the causal backward chain.
        3. Compiles a Markdown runbook detailing causes and step-by-step mitigation actions.
        4. Saves the runbook to disk and vector-indexes it.
        """
        # Step 1: Ops analysis
        ops_output = await self.ops_agent.execute(
            task_id="rca-ops",
            description=f"Analyze incident {incident_id}",
            parameters={"target_id": incident_id}
        )

        # Step 2: Causal chain trace
        causal_chain = self.reasoning.backward_chain_why(incident_id)

        # Step 3: Markdown compilation
        lines = [
            f"# AegisDX Operations Runbook: Remediation of {incident_id}",
            f"**Generated At**: {time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"**Causal Confidence Level**: {causal_chain.confidence:.0%}",
            "",
            "## 1. Executive Summary",
            f"This runbook outlines the diagnosed root cause and step-by-step remediation actions for **{incident_id}**.",
            "",
            "## 2. Root Cause Diagnostic Chain",
            "The symbolic reasoning engine traced the following causal sequence:"
        ]

        if causal_chain.steps:
            for idx, step in enumerate(causal_chain.steps):
                lines.append(f"- **Step {idx+1}**: {step['reasoning']} (Confidence: {step['confidence']:.0%}, Evidence: {step['evidence']})")
        else:
            lines.append("- No explicit causal chain discovered in the knowledge graph. Defaulting to statistical analysis.")

        lines.extend([
            "",
            "## 3. Telemetry Findings (Ops Agent)",
            "Observations recorded from system metrics:"
        ])

        for finding in ops_output.findings:
            lines.append(f"- **{finding.title}**: {finding.description}")

        lines.extend([
            "",
            "## 4. Remediation Action Plan",
            "Execute the following steps in order to resolve the incident and prevent cascading failures:"
        ])


        # Deduplicate mitigations
        deduped_actions = set()
        step_idx = 1
        for rec in ops_output.recommendations:
            if rec.action not in deduped_actions:
                deduped_actions.add(rec.action)
                lines.append(f"{step_idx}. **{rec.action}** (Priority: {rec.priority})")
                lines.append(f"   *Rationale*: {rec.rationale}")
                step_idx += 1

        runbook_content = "\n".join(lines)

        # Step 4: Save to directory
        os.makedirs(RUNBOOKS_DIR, exist_ok=True)
        filename = f"runbook_{incident_id.lower().replace('-', '_')}.md"
        filepath = os.path.join(RUNBOOKS_DIR, filename)

        with open(filepath, "w") as f:
            f.write(runbook_content)

        # Index runbook in Qdrant if connected
        if self.twin_client and self.twin_client.connected_qdrant:
            try:
                vector = get_mock_embedding(runbook_content)
                vector_id = int(hashlib.md5(incident_id.encode("utf-8")).hexdigest(), 16) % (10**9)
                self.twin_client.qdrant.upsert(
                    collection_name="incidents",
                    points=[
                        {
                            "id": vector_id,
                            "vector": vector,
                            "payload": {
                                "incident_id": incident_id,
                                "title": f"Runbook for {incident_id}",
                                "description": runbook_content[:500],
                                "status": "RUNBOOK"
                            }
                        }
                    ]
                )
                logger.info(f"Indexed runbook for {incident_id} in Qdrant.")
            except Exception as e:
                logger.warning(f"Failed to vector-index runbook: {e}")

        logger.info(f"Runbook compiled and saved to {filepath}")
        return runbook_content
