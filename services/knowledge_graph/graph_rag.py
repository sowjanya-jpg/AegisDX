"""
AegisDX GraphRAG Retrieval Engine.

Implements graph-walking retrieval that traverses the knowledge graph
rather than relying on pure vector similarity. Includes benchmarking
against vector-only RAG for hallucination rate comparison.

Architecture: §5 AI/ML stack — RAG + GraphRAG.
"""
import logging
import time
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass, field
from mcp_framework.twin_client import DigitalTwinClient, get_mock_embedding
from services.knowledge_graph.causal_graph import KnowledgeGraphLayer
from services.knowledge_graph.symbolic_reasoning import SymbolicReasoningEngine
from mcp_framework.llm_provider import BaseLLM, get_llm

logger = logging.getLogger("graph_rag")


@dataclass
class RetrievalResult:
    """A single result from retrieval."""
    id: str
    content: str
    score: float
    source: str  # "graph" or "vector"
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RAGResponse:
    """Full RAG response with retrieved context and generated answer."""
    query: str
    answer: str
    retrieved_context: List[RetrievalResult]
    retrieval_method: str  # "graph_rag", "vector_rag", "hybrid"
    latency_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


class GraphRAGEngine:
    """
    Graph-walking retrieval engine that traverses the knowledge graph
    to build context for LLM generation.

    Key advantage over vector-only RAG: follows explicit causal/dependency
    relationships to retrieve structurally relevant context, reducing
    hallucination on relational queries.
    """

    def __init__(
        self,
        knowledge_graph: Optional[KnowledgeGraphLayer] = None,
        reasoning_engine: Optional[SymbolicReasoningEngine] = None,
        twin_client: Optional[DigitalTwinClient] = None,
        llm: Optional[BaseLLM] = None,
    ):
        self.kg = knowledge_graph
        self.reasoning = reasoning_engine
        self.twin_client = twin_client
        self.llm = llm or get_llm()

    # --- GraphRAG: Graph-Walking Retrieval ---

    async def retrieve_graph(self, query: str, seed_node_ids: Optional[List[str]] = None, max_hops: int = 3) -> List[RetrievalResult]:
        """
        Walk the knowledge graph from seed nodes to retrieve relevant context.

        Strategy:
        1. Identify seed nodes from the query (by keyword matching or explicit IDs).
        2. Walk CAUSES, DEPENDS_ON, MITIGATED_BY edges up to max_hops.
        3. Collect node descriptions and edge evidence as context.
        """
        if not self.kg:
            return []

        results = []
        visited = set()

        # Step 1: Find seed nodes
        seeds = seed_node_ids or self._identify_seeds(query)

        # Step 2: BFS graph walk
        frontier = [(seed, 0) for seed in seeds]

        while frontier:
            node_id, depth = frontier.pop(0)
            if node_id in visited or depth > max_hops:
                continue
            visited.add(node_id)

            node = self.kg._nodes.get(node_id)
            if node:
                score = 1.0 / (1.0 + depth * 0.3)  # Decay score by distance
                results.append(RetrievalResult(
                    id=node_id,
                    content=self._node_to_text(node),
                    score=score,
                    source="graph",
                    metadata={"depth": depth, "node_type": node.get("type", "Unknown")}
                ))

            # Expand neighbors via edges
            for edge in self.kg._edges:
                neighbor = None
                direction = None
                if edge["source_id"] == node_id:
                    neighbor = edge["target_id"]
                    direction = "outgoing"
                elif edge["target_id"] == node_id:
                    neighbor = edge["source_id"]
                    direction = "incoming"

                if neighbor and neighbor not in visited:
                    # Add edge evidence as context
                    if edge.get("evidence"):
                        results.append(RetrievalResult(
                            id=f"{edge['source_id']}->{edge['target_id']}",
                            content=f"[{edge['edge_type']}] {edge.get('evidence', '')} (Confidence: {edge.get('confidence', 0):.0%})",
                            score=1.0 / (1.0 + (depth + 0.5) * 0.3),
                            source="graph",
                            metadata={"edge_type": edge["edge_type"], "direction": direction}
                        ))
                    frontier.append((neighbor, depth + 1))

        # Sort by score descending
        results.sort(key=lambda r: r.score, reverse=True)
        return results

    # --- Vector-Only RAG (Baseline) ---

    async def retrieve_vector(self, query: str, top_k: int = 5) -> List[RetrievalResult]:
        """
        Pure vector similarity retrieval using Qdrant.
        Used as baseline for hallucination comparison.
        """
        results = []

        if self.twin_client and self.twin_client.connected_qdrant:
            query_vector = get_mock_embedding(query)
            try:
                hits = self.twin_client.qdrant.search(
                    collection_name="incidents",
                    query_vector=query_vector,
                    limit=top_k
                )
                for hit in hits:
                    results.append(RetrievalResult(
                        id=hit.payload.get("incident_id", str(hit.id)),
                        content=f"{hit.payload.get('title', '')}: {hit.payload.get('description', '')}",
                        score=hit.score,
                        source="vector",
                        metadata=hit.payload
                    ))
            except Exception as e:
                logger.warning(f"Vector retrieval failed: {e}")

        # Offline fallback: return mock vector results
        if not results and self.kg:
            for node_id, node in self.kg._nodes.items():
                if node.get("type") == "Incident":
                    # Simple keyword overlap score
                    desc = node.get("description", "").lower()
                    query_words = set(query.lower().split())
                    desc_words = set(desc.split())
                    overlap = len(query_words & desc_words)
                    score = overlap / max(len(query_words), 1)
                    results.append(RetrievalResult(
                        id=node_id,
                        content=f"{node.get('name', '')}: {node.get('description', '')}",
                        score=score,
                        source="vector",
                        metadata={"type": node.get("type")}
                    ))

            results.sort(key=lambda r: r.score, reverse=True)
            results = results[:top_k]

        return results

    # --- Hybrid RAG ---

    async def query(self, query: str, method: str = "graph_rag", seed_nodes: Optional[List[str]] = None) -> RAGResponse:
        """
        Full RAG pipeline: retrieve context then generate answer.

        Methods:
        - "graph_rag": Graph-walking retrieval + reasoning chains
        - "vector_rag": Pure vector similarity
        - "hybrid": Both methods combined
        """
        start_time = time.time()

        if method == "graph_rag":
            context = await self.retrieve_graph(query, seed_nodes)
            # Also include reasoning chains if available
            reasoning_context = await self._get_reasoning_context(query, seed_nodes)
            context.extend(reasoning_context)
        elif method == "vector_rag":
            context = await self.retrieve_vector(query)
        elif method == "hybrid":
            graph_ctx = await self.retrieve_graph(query, seed_nodes)
            vector_ctx = await self.retrieve_vector(query)
            reasoning_ctx = await self._get_reasoning_context(query, seed_nodes)
            context = graph_ctx + vector_ctx + reasoning_ctx
            # Deduplicate by ID
            seen_ids = set()
            deduped = []
            for r in context:
                if r.id not in seen_ids:
                    seen_ids.add(r.id)
                    deduped.append(r)
            context = deduped
        else:
            context = await self.retrieve_graph(query, seed_nodes)

        # Build prompt with retrieved context
        context_text = "\n".join([
            f"[{r.source.upper()}, Score: {r.score:.2f}] {r.content}"
            for r in context[:15]  # Limit context window
        ])

        prompt = (
            f"Answer the following question using ONLY the provided context. "
            f"If the context does not contain enough information, say so explicitly.\n\n"
            f"Context:\n{context_text}\n\n"
            f"Question: {query}\n\n"
            f"Provide a clear, factual answer with references to the context sources."
        )

        answer = await self.llm.generate(prompt)

        elapsed = (time.time() - start_time) * 1000

        return RAGResponse(
            query=query,
            answer=answer,
            retrieved_context=context,
            retrieval_method=method,
            latency_ms=round(elapsed, 2),
            metadata={
                "context_items": len(context),
                "graph_items": sum(1 for c in context if c.source == "graph"),
                "vector_items": sum(1 for c in context if c.source == "vector"),
                "reasoning_items": sum(1 for c in context if c.source == "reasoning"),
            }
        )

    # --- Helpers ---

    def _identify_seeds(self, query: str) -> List[str]:
        """Identify seed nodes from query keywords."""
        if not self.kg:
            return []

        seeds = []
        query_lower = query.lower()

        for node_id, node in self.kg._nodes.items():
            name = node.get("name", "").lower()
            desc = node.get("description", "").lower()
            if any(word in query_lower for word in name.split() if len(word) > 3):
                seeds.append(node_id)
            elif any(word in query_lower for word in desc.split() if len(word) > 3):
                seeds.append(node_id)

        # Also check for explicit IDs
        for node_id in self.kg._nodes:
            if node_id.lower() in query_lower:
                if node_id not in seeds:
                    seeds.append(node_id)

        return seeds

    def _node_to_text(self, node: Dict[str, Any]) -> str:
        """Convert a node to a text representation for context."""
        parts = []
        node_type = node.get("type", "Unknown")
        parts.append(f"[{node_type}]")
        if node.get("name"):
            parts.append(node["name"])
        if node.get("description"):
            parts.append(f"- {node['description']}")
        if node.get("action"):
            parts.append(f"Action: {node['action']}")
        if node.get("confidence"):
            parts.append(f"(Confidence: {node['confidence']:.0%})")
        return " ".join(parts)

    async def _get_reasoning_context(self, query: str, seed_nodes: Optional[List[str]] = None) -> List[RetrievalResult]:
        """Get reasoning chain context from the symbolic engine."""
        results = []
        if not self.reasoning:
            return results

        targets = seed_nodes or self._identify_seeds(query)
        for target in targets:
            chain = self.reasoning.backward_chain_why(target)
            for step in chain.steps:
                results.append(RetrievalResult(
                    id=f"reasoning-{step['cause_id']}->{step['effect_id']}",
                    content=f"[CAUSAL CHAIN] {step['reasoning']} (Confidence: {step['confidence']:.0%}, Evidence: {step['evidence']})",
                    score=step["confidence"],
                    source="reasoning",
                    metadata={"depth": step["depth"]}
                ))

        return results


# --- Benchmarking ---

@dataclass
class BenchmarkResult:
    """Result of a RAG method benchmark."""
    method: str
    query: str
    answer: str
    context_items: int
    latency_ms: float
    # Hallucination detection: does the answer contain claims NOT in context?
    grounded_claims: int = 0
    total_claims: int = 0
    grounding_score: float = 0.0  # grounded_claims / total_claims


async def benchmark_rag_methods(
    engine: GraphRAGEngine,
    test_queries: List[Dict[str, Any]],
) -> Dict[str, List[BenchmarkResult]]:
    """
    Benchmark GraphRAG vs VectorRAG on a set of test queries.
    Measures: latency, context quality, and grounding score (inverse of hallucination).
    """
    results = {"graph_rag": [], "vector_rag": []}

    for test in test_queries:
        query = test["query"]
        seed_nodes = test.get("seed_nodes", None)
        expected_facts = test.get("expected_facts", [])

        for method in ["graph_rag", "vector_rag"]:
            response = await engine.query(query, method=method, seed_nodes=seed_nodes)

            # Simple grounding check: how many expected facts appear in the context?
            grounded = 0
            for fact in expected_facts:
                for ctx in response.retrieved_context:
                    if fact.lower() in ctx.content.lower():
                        grounded += 1
                        break

            total = max(len(expected_facts), 1)
            grounding_score = grounded / total

            results[method].append(BenchmarkResult(
                method=method,
                query=query,
                answer=response.answer,
                context_items=len(response.retrieved_context),
                latency_ms=response.latency_ms,
                grounded_claims=grounded,
                total_claims=total,
                grounding_score=grounding_score
            ))

    return results
