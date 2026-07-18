"""
AegisDX Response Composer.

Merges outputs from multiple specialist agents into a single coherent response
with source attribution, deduplication, and conflict resolution.
"""
import logging
from typing import List
from services.agents.agent_types import (
    AgentOutput, ComposedResponse, ComposedSection, Recommendation,
    SourceReference, AuditEntry
)
from mcp_framework.llm_provider import BaseLLM, get_llm

logger = logging.getLogger("response_composer")


class ResponseComposer:
    def __init__(self, llm: BaseLLM = None):
        self.llm = llm or get_llm()

    async def compose(self, query: str, agent_outputs: List[AgentOutput]) -> ComposedResponse:
        """
        Merge multiple AgentOutputs into a single ComposedResponse.
        1. Build sections from each agent's findings.
        2. Merge and deduplicate recommendations.
        3. Resolve conflicts by comparing confidence scores.
        4. Add audit trail.
        """
        audit_trail = []
        sections = []
        all_recommendations = []

        # --- Step 1: Build sections from each agent ---
        for output in agent_outputs:
            audit_trail.append(AuditEntry(
                agent=output.agent_name,
                action="executed",
                detail=f"Task {output.task_id} ({output.task_type.value}) completed in {output.execution_time_ms}ms"
            ))

            # Create a section for this agent's findings
            finding_lines = []
            section_sources = []

            for finding in output.findings:
                finding_lines.append(
                    f"**{finding.title}** (Confidence: {finding.confidence:.0%})\n"
                    f"{finding.description}"
                )
                section_sources.extend(finding.sources)

            if finding_lines:
                sections.append(ComposedSection(
                    title=f"{output.agent_name.replace('_', ' ').title()} Analysis",
                    content="\n\n".join(finding_lines),
                    sources=section_sources
                ))

            # Collect recommendations
            all_recommendations.extend(output.recommendations)

        # --- Step 2: Deduplicate recommendations ---
        deduplicated = self._deduplicate_recommendations(all_recommendations)

        # --- Step 3: Sort by priority ---
        priority_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
        deduplicated.sort(key=lambda r: priority_order.get(r.priority, 4))

        audit_trail.append(AuditEntry(
            agent="response_composer",
            action="composed",
            detail=f"Merged {len(agent_outputs)} agent outputs into {len(sections)} sections with {len(deduplicated)} recommendations"
        ))

        return ComposedResponse(
            query=query,
            sections=sections,
            recommendations=deduplicated,
            audit_trail=audit_trail,
            agent_outputs=agent_outputs,
            metadata={
                "agents_consulted": [o.agent_name for o in agent_outputs],
                "total_findings": sum(len(o.findings) for o in agent_outputs),
                "total_recommendations": len(deduplicated)
            }
        )

    def _deduplicate_recommendations(self, recommendations: List[Recommendation]) -> List[Recommendation]:
        """
        Deduplicate recommendations based on action text similarity.
        When duplicates are found, keep the one with higher priority.
        """
        seen = {}
        priority_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}

        for rec in recommendations:
            # Simple normalization for matching
            key = rec.action.lower().strip()

            if key not in seen:
                seen[key] = rec
            else:
                # Keep the higher-priority version
                existing_priority = priority_order.get(seen[key].priority, 4)
                new_priority = priority_order.get(rec.priority, 4)
                if new_priority < existing_priority:
                    # Merge sources from both
                    merged_sources = seen[key].sources + rec.sources
                    rec.sources = merged_sources
                    seen[key] = rec
                else:
                    # Keep existing but merge sources
                    seen[key].sources = seen[key].sources + rec.sources

        return list(seen.values())
