"""
AegisDX Knowledge Agent — Enterprise Knowledge Graph Specialist.

Answers "why did X happen?" queries using the symbolic reasoning engine
and GraphRAG retrieval. Produces traceable, auditable explanations.

Architecture: §4 Module 7.
"""
import time
import logging
from typing import Optional
from services.agents.agent_types import (
    AgentOutput, Finding, Recommendation, SourceReference, TaskType
)
from mcp_framework.llm_provider import BaseLLM, get_llm
from services.knowledge_graph.causal_graph import KnowledgeGraphLayer, build_sample_knowledge_graph
from services.knowledge_graph.symbolic_reasoning import SymbolicReasoningEngine
from services.knowledge_graph.graph_rag import GraphRAGEngine

logger = logging.getLogger("knowledge_agent")


class KnowledgeAgent:
    """
    Specialist agent that answers knowledge queries using:
    1. Symbolic backward-chaining for causal "why" queries
    2. GraphRAG for context-enriched retrieval
    3. LLM narrative generation for human-readable explanations
    """

    def __init__(
        self,
        llm: Optional[BaseLLM] = None,
        knowledge_graph: Optional[KnowledgeGraphLayer] = None,
        reasoning_engine: Optional[SymbolicReasoningEngine] = None,
        graph_rag: Optional[GraphRAGEngine] = None,
    ):
        self.llm = llm or get_llm()
        self.kg = knowledge_graph or build_sample_knowledge_graph()
        self.reasoning = reasoning_engine or SymbolicReasoningEngine(knowledge_graph=self.kg, llm=self.llm)
        self.graph_rag = graph_rag or GraphRAGEngine(knowledge_graph=self.kg, reasoning_engine=self.reasoning, llm=self.llm)
        self.name = "knowledge_agent"

        # Load facts and run forward chaining on init
        self.reasoning.load_facts_from_graph()
        self.reasoning.forward_chain()

    async def execute(self, task_id: str, description: str, parameters: dict = None) -> AgentOutput:
        """
        Execute a knowledge query.
        Routes to the appropriate strategy based on query type:
        - "why" queries → backward-chain + explain
        - General knowledge → GraphRAG retrieval
        """
        start_time = time.time()
        parameters = parameters or {}

        query_lower = description.lower()

        if any(kw in query_lower for kw in ["why", "root cause", "what caused", "reason for"]):
            output = await self._handle_why_query(task_id, description, parameters)
        else:
            output = await self._handle_knowledge_query(task_id, description, parameters)

        output.execution_time_ms = round((time.time() - start_time) * 1000, 2)
        return output

    async def _handle_why_query(self, task_id: str, description: str, parameters: dict) -> AgentOutput:
        """Handle a 'why did X happen?' query with symbolic reasoning."""
        # Identify the target entity from the query
        target_id = parameters.get("target_id")
        if not target_id:
            target_id = self._extract_target_id(description)

        if not target_id:
            return AgentOutput(
                agent_name=self.name,
                task_id=task_id,
                task_type=TaskType.KNOWLEDGE_QUERY,
                findings=[Finding(
                    title="Unable to identify target",
                    description="Could not determine which entity to analyze. Please specify an incident or service ID.",
                    confidence=0.3,
                    sources=[SourceReference(agent=self.name, tool="query_parser", detail="No entity matched")]
                )]
            )

        # Run symbolic reasoning
        explanation = await self.reasoning.explain_why(target_id)

        findings = []

        # Add each reasoning step as a finding
        for i, step in enumerate(explanation.get("reasoning_chain", [])):
            findings.append(Finding(
                title=f"Causal Step {i+1}: {step.get('cause_id', 'Unknown')} → {step.get('effect_id', 'Unknown')}",
                description=step.get("reasoning", ""),
                severity=None,
                confidence=step.get("confidence", 0.0),
                sources=[SourceReference(
                    agent=self.name,
                    tool="symbolic_backward_chain",
                    detail=f"Evidence: {step.get('evidence', 'N/A')}"
                )]
            ))

        # Add narrative as a top-level finding
        findings.append(Finding(
            title="Root-Cause Narrative",
            description=explanation.get("narrative", "No narrative generated."),
            confidence=explanation.get("confidence", 0.0),
            sources=[SourceReference(
                agent=self.name,
                tool="llm_narrative_generation",
                detail=f"Generated from {explanation.get('facts_used_count', 0)} facts"
            )]
        ))

        # Build recommendations from mitigations
        recommendations = []
        for mit in explanation.get("mitigations", []):
            recommendations.append(Recommendation(
                action=mit.get("action", "Unknown action"),
                priority="HIGH" if mit.get("effectiveness", 0) > 0.8 else "MEDIUM",
                rationale=f"Known mitigation with {mit.get('effectiveness', 0):.0%} effectiveness",
                sources=[SourceReference(
                    agent=self.name,
                    tool="knowledge_graph_mitigations",
                    detail=f"Mitigation {mit.get('id', 'Unknown')}"
                )]
            ))

        return AgentOutput(
            agent_name=self.name,
            task_id=task_id,
            task_type=TaskType.KNOWLEDGE_QUERY,
            findings=findings,
            recommendations=recommendations,
            raw_response=explanation.get("narrative", ""),
            metadata={
                "query_type": "why",
                "target_id": target_id,
                "reasoning_steps": len(explanation.get("reasoning_chain", [])),
                "facts_used": explanation.get("facts_used_count", 0),
                "traceable": explanation.get("traceable", True)
            }
        )

    async def _handle_knowledge_query(self, task_id: str, description: str, parameters: dict) -> AgentOutput:
        """Handle a general knowledge query using GraphRAG."""
        seed_nodes = parameters.get("seed_nodes")
        rag_response = await self.graph_rag.query(description, method="graph_rag", seed_nodes=seed_nodes)

        findings = [
            Finding(
                title="Knowledge Query Result",
                description=rag_response.answer,
                confidence=0.85,
                sources=[SourceReference(
                    agent=self.name,
                    tool="graph_rag",
                    detail=f"Retrieved {len(rag_response.retrieved_context)} context items"
                )]
            )
        ]

        # Add top context items as supporting findings
        for ctx in rag_response.retrieved_context[:5]:
            findings.append(Finding(
                title=f"Supporting Context: {ctx.id}",
                description=ctx.content,
                confidence=ctx.score,
                sources=[SourceReference(
                    agent=self.name,
                    tool=f"{ctx.source}_retrieval",
                    detail=f"Score: {ctx.score:.2f}"
                )]
            ))

        return AgentOutput(
            agent_name=self.name,
            task_id=task_id,
            task_type=TaskType.KNOWLEDGE_QUERY,
            findings=findings,
            raw_response=rag_response.answer,
            metadata={
                "query_type": "knowledge",
                "retrieval_method": rag_response.retrieval_method,
                "context_items": len(rag_response.retrieved_context),
                "latency_ms": rag_response.latency_ms
            }
        )

    def _extract_target_id(self, query: str) -> Optional[str]:
        """Extract a target entity ID from the query."""
        query_upper = query.upper()

        # Check for explicit IDs like INC-101, svc-kafka, etc.
        import re
        id_patterns = [
            r'(INC-\d+)',
            r'(svc-[\w-]+)',
            r'(cause-[\w-]+)',
        ]
        for pattern in id_patterns:
            match = re.search(pattern, query, re.IGNORECASE)
            if match:
                return match.group(1)

        # Keyword-based fallback using knowledge graph nodes
        query_lower = query.lower()
        best_match = None
        best_score = 0

        for node_id, node in self.kg._nodes.items():
            name = node.get("name", "").lower()
            desc = node.get("description", "").lower()
            query_words = set(query_lower.split())
            name_words = set(name.split())
            desc_words = set(desc.split())

            score = len(query_words & name_words) + len(query_words & desc_words) * 0.5
            if score > best_score:
                best_score = score
                best_match = node_id

        return best_match if best_score >= 1.0 else None
