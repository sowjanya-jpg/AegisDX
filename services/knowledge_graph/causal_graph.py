"""
AegisDX Causal Knowledge Graph Layer.

Extends the Neo4j schema from Epic 3 with causal edges:
  - CAUSES: X causes Y (incident → root cause → downstream effects)
  - DEPENDS_ON: Service X depends on Service Y
  - MITIGATED_BY: Incident X mitigated by Action Y

Provides backfill ingestion from documentation and ticket history.
Architecture: §4 Module 7 — Enterprise Knowledge Graph + Neuro-Symbolic Reasoning.
"""
import logging
import hashlib
from typing import Dict, Any, List, Optional, Tuple
from mcp_framework.twin_client import DigitalTwinClient, get_mock_embedding

logger = logging.getLogger("knowledge_graph")


# --- Causal Edge Types ---
CAUSAL_EDGE_TYPES = ["CAUSES", "DEPENDS_ON", "MITIGATED_BY", "PRECEDES", "CORRELATES_WITH"]


class KnowledgeGraphLayer:
    """
    Extends the Digital Twin's Neo4j graph with causal/dependency edges
    and provides structured traversal for reasoning.
    """

    def __init__(self, twin_client: Optional[DigitalTwinClient] = None):
        self.twin_client = twin_client
        # In-memory graph for offline operation
        self._nodes: Dict[str, Dict[str, Any]] = {}
        self._edges: List[Dict[str, Any]] = []

    # --- Schema Extension ---

    def apply_schema_constraints(self):
        """Apply Neo4j constraints and indexes for causal graph entities."""
        if not self.twin_client or not self.twin_client.connected_neo4j:
            logger.info("[OFFLINE] Schema constraints not applied (no Neo4j connection).")
            return

        constraints = [
            "CREATE CONSTRAINT IF NOT EXISTS FOR (s:Service) REQUIRE s.id IS UNIQUE",
            "CREATE CONSTRAINT IF NOT EXISTS FOR (c:CausalFact) REQUIRE c.id IS UNIQUE",
            "CREATE CONSTRAINT IF NOT EXISTS FOR (m:Mitigation) REQUIRE m.id IS UNIQUE",
            "CREATE INDEX IF NOT EXISTS FOR (s:Service) ON (s.name)",
            "CREATE INDEX IF NOT EXISTS FOR (c:CausalFact) ON (c.category)",
        ]
        for q in constraints:
            self.twin_client.execute_cypher(q)
        logger.info("Applied knowledge graph schema constraints.")

    # --- Node Operations ---

    def add_service(self, service_id: str, name: str, tier: str = "STANDARD", **properties) -> Dict:
        """Add a Service node to the knowledge graph."""
        node = {"id": service_id, "name": name, "tier": tier, **properties}
        self._nodes[service_id] = {"type": "Service", **node}

        if self.twin_client and self.twin_client.connected_neo4j:
            props = {k: v for k, v in node.items()}
            self.twin_client.execute_cypher(
                "MERGE (s:Service {id: $id}) SET s += $props RETURN s",
                {"id": service_id, "props": props}
            )
        return node

    def add_causal_fact(self, fact_id: str, description: str, category: str = "OPERATIONAL", confidence: float = 0.9, **properties) -> Dict:
        """Add a CausalFact node — a piece of causal knowledge."""
        node = {"id": fact_id, "description": description, "category": category, "confidence": confidence, **properties}
        self._nodes[fact_id] = {"type": "CausalFact", **node}

        if self.twin_client and self.twin_client.connected_neo4j:
            self.twin_client.execute_cypher(
                "MERGE (c:CausalFact {id: $id}) SET c.description = $desc, c.category = $cat, c.confidence = $conf RETURN c",
                {"id": fact_id, "desc": description, "cat": category, "conf": confidence}
            )
        return node

    def add_mitigation(self, mitigation_id: str, action: str, effectiveness: float = 0.8, **properties) -> Dict:
        """Add a Mitigation node — a known remediation action."""
        node = {"id": mitigation_id, "action": action, "effectiveness": effectiveness, **properties}
        self._nodes[mitigation_id] = {"type": "Mitigation", **node}

        if self.twin_client and self.twin_client.connected_neo4j:
            self.twin_client.execute_cypher(
                "MERGE (m:Mitigation {id: $id}) SET m.action = $action, m.effectiveness = $eff RETURN m",
                {"id": mitigation_id, "action": action, "eff": effectiveness}
            )
        return node

    # --- Edge Operations ---

    def add_causal_edge(self, source_id: str, target_id: str, edge_type: str, confidence: float = 0.9, evidence: str = "") -> Dict:
        """Add a causal edge between two nodes."""
        if edge_type not in CAUSAL_EDGE_TYPES:
            raise ValueError(f"Invalid edge type: {edge_type}. Must be one of {CAUSAL_EDGE_TYPES}")

        edge = {
            "source_id": source_id,
            "target_id": target_id,
            "edge_type": edge_type,
            "confidence": confidence,
            "evidence": evidence
        }
        self._edges.append(edge)

        if self.twin_client and self.twin_client.connected_neo4j:
            query = f"""
            MATCH (a {{id: $source_id}})
            MATCH (b {{id: $target_id}})
            MERGE (a)-[r:{edge_type}]->(b)
            SET r.confidence = $confidence, r.evidence = $evidence
            RETURN r
            """
            self.twin_client.execute_cypher(query, {
                "source_id": source_id,
                "target_id": target_id,
                "confidence": confidence,
                "evidence": evidence
            })
        return edge

    # --- Graph Traversal for Reasoning ---

    def get_causal_chain(self, node_id: str, max_depth: int = 5) -> List[Dict[str, Any]]:
        """
        Backward-chain from a node to find all causes.
        Returns a list of steps in the causal chain.
        """
        if self.twin_client and self.twin_client.connected_neo4j:
            query = """
            MATCH path = (target {id: $node_id})<-[:CAUSES*1..%d]-(cause)
            RETURN [n IN nodes(path) | {id: n.id, description: coalesce(n.description, n.title, n.name), type: labels(n)[0]}] as chain,
                   [r IN relationships(path) | {type: type(r), confidence: r.confidence, evidence: r.evidence}] as edges
            ORDER BY length(path) DESC
            LIMIT 10
            """ % max_depth
            return self.twin_client.execute_cypher(query, {"node_id": node_id})

        # Offline traversal
        return self._offline_causal_chain(node_id, max_depth)

    def _offline_causal_chain(self, node_id: str, max_depth: int, visited: set = None) -> List[Dict[str, Any]]:
        """In-memory backward-chaining for offline operation."""
        if visited is None:
            visited = set()
        if node_id in visited or max_depth <= 0:
            return []
        visited.add(node_id)

        chains = []
        for edge in self._edges:
            if edge["target_id"] == node_id and edge["edge_type"] == "CAUSES":
                source = self._nodes.get(edge["source_id"], {"id": edge["source_id"]})
                target = self._nodes.get(node_id, {"id": node_id})
                step = {
                    "chain": [
                        {"id": source.get("id"), "description": source.get("description", source.get("name", "")), "type": source.get("type", "Unknown")},
                        {"id": target.get("id"), "description": target.get("description", target.get("name", "")), "type": target.get("type", "Unknown")}
                    ],
                    "edges": [{"type": "CAUSES", "confidence": edge["confidence"], "evidence": edge["evidence"]}]
                }
                chains.append(step)
                # Recurse upstream
                upstream = self._offline_causal_chain(edge["source_id"], max_depth - 1, visited)
                chains.extend(upstream)
        return chains

    def get_dependencies(self, node_id: str) -> List[Dict[str, Any]]:
        """Find all nodes that a given node depends on."""
        if self.twin_client and self.twin_client.connected_neo4j:
            query = """
            MATCH (source {id: $node_id})-[:DEPENDS_ON*1..3]->(dep)
            RETURN dep.id as id, dep.name as name, labels(dep)[0] as type
            """
            return self.twin_client.execute_cypher(query, {"node_id": node_id})

        # Offline
        deps = []
        for edge in self._edges:
            if edge["source_id"] == node_id and edge["edge_type"] == "DEPENDS_ON":
                dep = self._nodes.get(edge["target_id"], {"id": edge["target_id"]})
                deps.append({"id": dep.get("id"), "name": dep.get("name", ""), "type": dep.get("type", "Unknown")})
        return deps

    def get_mitigations(self, node_id: str) -> List[Dict[str, Any]]:
        """Find all known mitigations for a given incident or causal fact."""
        if self.twin_client and self.twin_client.connected_neo4j:
            query = """
            MATCH (source {id: $node_id})-[:MITIGATED_BY]->(m:Mitigation)
            RETURN m.id as id, m.action as action, m.effectiveness as effectiveness
            """
            return self.twin_client.execute_cypher(query, {"node_id": node_id})

        # Offline
        mits = []
        for edge in self._edges:
            if edge["source_id"] == node_id and edge["edge_type"] == "MITIGATED_BY":
                mit = self._nodes.get(edge["target_id"], {"id": edge["target_id"]})
                mits.append({"id": mit.get("id"), "action": mit.get("action", ""), "effectiveness": mit.get("effectiveness", 0.0)})
        return mits

    # --- Backfill Ingestion ---

    def backfill_from_ticket_history(self, tickets: List[Dict[str, Any]]):
        """
        Backfill the knowledge graph from historical ticket data.
        Extracts causal patterns from resolved tickets:
        - root_cause field → CausalFact node + CAUSES edge
        - resolution field → Mitigation node + MITIGATED_BY edge
        """
        for ticket in tickets:
            ticket_id = ticket.get("id")
            root_cause = ticket.get("root_cause")
            resolution = ticket.get("resolution")

            # Create causal fact from root cause
            if root_cause:
                fact_id = f"CAUSE-{hashlib.md5(root_cause.encode()).hexdigest()[:8]}"
                self.add_causal_fact(
                    fact_id=fact_id,
                    description=root_cause,
                    category="HISTORICAL",
                    confidence=0.85
                )
                self.add_causal_edge(
                    source_id=fact_id,
                    target_id=ticket_id,
                    edge_type="CAUSES",
                    confidence=0.85,
                    evidence=f"Root cause from ticket {ticket_id}"
                )

            # Create mitigation from resolution
            if resolution:
                mit_id = f"MIT-{hashlib.md5(resolution.encode()).hexdigest()[:8]}"
                self.add_mitigation(
                    mitigation_id=mit_id,
                    action=resolution,
                    effectiveness=0.8
                )
                self.add_causal_edge(
                    source_id=ticket_id,
                    target_id=mit_id,
                    edge_type="MITIGATED_BY",
                    confidence=0.8,
                    evidence=f"Resolution from ticket {ticket_id}"
                )

        logger.info(f"Backfilled {len(tickets)} tickets into knowledge graph.")

    def backfill_service_dependencies(self, dependencies: List[Dict[str, Any]]):
        """
        Backfill service dependency data.
        Each entry: {source: "service-a", target: "service-b", criticality: "HIGH"}
        """
        for dep in dependencies:
            source_id = dep["source"]
            target_id = dep["target"]
            self.add_service(source_id, name=source_id)
            self.add_service(target_id, name=target_id)
            self.add_causal_edge(
                source_id=source_id,
                target_id=target_id,
                edge_type="DEPENDS_ON",
                confidence=0.95,
                evidence=f"Service dependency: {dep.get('criticality', 'STANDARD')}"
            )
        logger.info(f"Backfilled {len(dependencies)} service dependencies.")


def build_sample_knowledge_graph() -> KnowledgeGraphLayer:
    """Build a sample knowledge graph for testing and development."""
    kg = KnowledgeGraphLayer()

    # Services
    kg.add_service("svc-kafka", name="Kafka Cluster", tier="CRITICAL")
    kg.add_service("svc-kong", name="Kong API Gateway", tier="CRITICAL")
    kg.add_service("svc-itsm", name="ITSM Connector", tier="HIGH")
    kg.add_service("svc-neo4j", name="Neo4j Database", tier="HIGH")
    kg.add_service("svc-twin", name="Digital Twin", tier="STANDARD")

    # Service dependencies
    kg.add_causal_edge("svc-itsm", "svc-kafka", "DEPENDS_ON", 0.95, "ITSM publishes events to Kafka")
    kg.add_causal_edge("svc-itsm", "svc-kong", "DEPENDS_ON", 0.95, "ITSM exposed via Kong gateway")
    kg.add_causal_edge("svc-twin", "svc-neo4j", "DEPENDS_ON", 0.95, "Twin stores state in Neo4j")
    kg.add_causal_edge("svc-twin", "svc-kafka", "DEPENDS_ON", 0.90, "Twin ingests events from Kafka")

    # Causal facts (operational knowledge)
    kg.add_causal_fact("cause-kafka-lag", "Kafka consumer group lag exceeds threshold due to broker resource contention", "OPERATIONAL", 0.88)
    kg.add_causal_fact("cause-pool-exhaust", "Database connection pool exhausted under peak load", "OPERATIONAL", 0.82)
    kg.add_causal_fact("cause-ssl-expire", "SSL certificate approaching expiration causing handshake failures", "SECURITY", 0.92)
    kg.add_causal_fact("cause-mem-leak", "Memory leak in event consumer causing OOM after sustained load", "OPERATIONAL", 0.75)

    # Causal chains: cause → incident/effect
    # Kafka lag causes ITSM timeout
    kg._nodes["INC-101"] = {"type": "Incident", "id": "INC-101", "description": "Kafka cluster connection timeout", "name": "Kafka cluster connection timeout", "status": "OPEN"}
    kg._nodes["INC-102"] = {"type": "Incident", "id": "INC-102", "description": "Kong gateway routing error", "name": "Kong gateway routing error", "status": "OPEN"}

    kg.add_causal_edge("cause-kafka-lag", "INC-101", "CAUSES", 0.85, "Consumer lag leads to connection timeouts")
    kg.add_causal_edge("cause-pool-exhaust", "INC-101", "CAUSES", 0.65, "Pool exhaustion contributes to timeout cascade")
    kg.add_causal_edge("cause-ssl-expire", "INC-102", "CAUSES", 0.90, "Expired SSL certs cause routing failures in Kong")

    # Mitigations
    kg.add_mitigation("mit-scale-consumers", "Scale Kafka consumer group horizontally", 0.85)
    kg.add_mitigation("mit-pool-increase", "Increase database connection pool limit to 200", 0.75)
    kg.add_mitigation("mit-cert-renewal", "Enable automated SSL certificate renewal via cert-manager", 0.95)
    kg.add_mitigation("mit-circuit-breaker", "Implement circuit breaker pattern on upstream calls", 0.80)

    kg.add_causal_edge("INC-101", "mit-scale-consumers", "MITIGATED_BY", 0.85, "Scaling consumers resolves lag")
    kg.add_causal_edge("INC-101", "mit-pool-increase", "MITIGATED_BY", 0.70, "Larger pool reduces exhaustion")
    kg.add_causal_edge("INC-101", "mit-circuit-breaker", "MITIGATED_BY", 0.80, "Circuit breaker prevents cascade")
    kg.add_causal_edge("INC-102", "mit-cert-renewal", "MITIGATED_BY", 0.95, "Auto-renewal prevents cert expiry")

    return kg
