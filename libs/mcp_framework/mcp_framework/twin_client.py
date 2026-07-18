import logging
import hashlib
from typing import Dict, Any, List, Tuple, Optional
from neo4j import GraphDatabase
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

logger = logging.getLogger("twin_client")

# --- Simple, zero-dependency offline embedding helper ---
def get_mock_embedding(text: str, dimension: int = 384) -> List[float]:
    """
    Generates a deterministic 384-dimensional vector from text using SHA-256 hashing.
    Ensures that the output vector is normalized.
    """
    if not text:
        return [0.0] * dimension
    
    # Hash the text
    hasher = hashlib.sha256(text.encode("utf-8"))
    digest = hasher.digest()
    
    # Generate floats based on chunk hashes
    vector = []
    for i in range(dimension):
        # Shift hash offset based on index to extract different bytes
        subhash = hashlib.sha256(digest + i.to_bytes(4, byteorder="big")).digest()
        val = int.from_bytes(subhash[:4], byteorder="big") / 4294967295.0
        # Convert to range [-1.0, 1.0]
        vector.append(val * 2.0 - 1.0)
    
    # Normalize the vector
    magnitude = sum(x**2 for x in vector) ** 0.5
    if magnitude > 0:
        vector = [x / magnitude for x in vector]
    return vector

class DigitalTwinClient:
    def __init__(
        self,
        neo4j_uri: str = "bolt://localhost:7687",
        neo4j_user: str = "neo4j",
        neo4j_password: str = "neo4j-secure-auth-token-2026",
        qdrant_host: str = "localhost",
        qdrant_port: int = 6333
    ):
        self.neo4j_uri = neo4j_uri
        self.neo4j_user = neo4j_user
        self.neo4j_password = neo4j_password
        self.qdrant_host = qdrant_host
        self.qdrant_port = qdrant_port
        
        self.driver = None
        self.qdrant = None
        self.connected_neo4j = False
        self.connected_qdrant = False

    def connect(self):
        # Connect to Neo4j
        try:
            self.driver = GraphDatabase.driver(
                self.neo4j_uri,
                auth=(self.neo4j_user, self.neo4j_password)
            )
            self.driver.verify_connectivity()
            self.connected_neo4j = True
            logger.info("Connected to Neo4j database.")
        except Exception as e:
            logger.warning(f"Neo4j connection failed: {e}. Twin will run in database-offline mode.")
            self.connected_neo4j = False

        # Connect to Qdrant
        try:
            self.qdrant = QdrantClient(host=self.qdrant_host, port=self.qdrant_port)
            # Create collection if it doesn't exist
            self._init_qdrant_collection()
            self.connected_qdrant = True
            logger.info("Connected to Qdrant vector database.")
        except Exception as e:
            logger.warning(f"Qdrant connection failed: {e}. Twin will run in database-offline mode.")
            self.connected_qdrant = False

    def _init_qdrant_collection(self):
        try:
            collections = self.qdrant.get_collections().collections
            collection_names = [c.name for c in collections]
            if "incidents" not in collection_names:
                self.qdrant.create_collection(
                    collection_name="incidents",
                    vectors_config=qmodels.VectorParams(
                        size=384,
                        distance=qmodels.Distance.COSINE
                    )
                )
                logger.info("Created 'incidents' vector collection in Qdrant.")
        except Exception as e:
            logger.error(f"Failed to initialize Qdrant collection: {e}")
            raise e

    def close(self):
        if self.driver:
            self.driver.close()

    # --- Neo4j Graph Operations ---
    
    def execute_cypher(self, query: str, parameters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        if not self.connected_neo4j or not self.driver:
            logger.info(f"[MOCK-CYPHER] Query: {query}, Params: {parameters}")
            return []
        
        with self.driver.session() as session:
            result = session.run(query, parameters or {})
            return [record.data() for record in result]

    def upsert_employee(self, employee_id: str, name: str, department: str, role: str, email: str):
        query = """
        MERGE (e:Employee {id: $id})
        SET e.name = $name,
            e.department = $department,
            e.role = $role,
            e.email = $email
        RETURN e
        """
        self.execute_cypher(query, {"id": employee_id, "name": name, "department": department, "role": role, "email": email})

    def upsert_incident(self, incident_id: str, title: str, description: str, status: str, severity: str, assignee_id: Optional[str] = None):
        # 1. Update/Merge Incident Node
        query = """
        MERGE (i:Incident {id: $id})
        SET i.title = $title,
            i.description = $description,
            i.status = $status,
            i.severity = $severity
        RETURN i
        """
        self.execute_cypher(query, {"id": incident_id, "title": title, "description": description, "status": status, "severity": severity})

        # 2. Update Assignee Relationship
        if assignee_id:
            rel_query = """
            MATCH (i:Incident {id: $inc_id})
            MATCH (e:Employee {id: $emp_id})
            MERGE (i)-[r:ASSIGNED_TO]->(e)
            RETURN r
            """
            self.execute_cypher(rel_query, {"inc_id": incident_id, "emp_id": assignee_id})
        else:
            # Delete relationship if assignee is None
            del_query = """
            MATCH (i:Incident {id: $inc_id})-[r:ASSIGNED_TO]->()
            DELETE r
            """
            self.execute_cypher(del_query, {"inc_id": incident_id})

        # 3. Vector Index Description in Qdrant
        if self.connected_qdrant and self.qdrant:
            try:
                vector = get_mock_embedding(description)
                # Numeric hash of string ID for integer Qdrant ID compatibility
                vector_id = int(hashlib.md5(incident_id.encode("utf-8")).hexdigest(), 16) % (10**9)
                self.qdrant.upsert(
                    collection_name="incidents",
                    points=[
                        qmodels.PointStruct(
                            id=vector_id,
                            vector=vector,
                            payload={
                                "incident_id": incident_id,
                                "title": title,
                                "description": description,
                                "severity": severity,
                                "status": status
                            }
                        )
                    ]
                )
                logger.info(f"Indexed incident '{incident_id}' in Qdrant vector database.")
            except Exception as e:
                logger.error(f"Failed to upsert vector in Qdrant: {e}")

    def upsert_billing_item(self, billing_id: str, service_name: str, cost: float, date: str, employee_id: Optional[str] = None):
        # 1. Merge Billing Item Node
        query = """
        MERGE (b:BillingItem {id: $id})
        SET b.service_name = $service_name,
            b.cost = $cost,
            b.date = $date
        RETURN b
        """
        self.execute_cypher(query, {"id": billing_id, "service_name": service_name, "cost": cost, "date": date})

        # 2. Relate to Employee if provided
        if employee_id:
            rel_query = """
            MATCH (b:BillingItem {id: $billing_id})
            MATCH (e:Employee {id: $emp_id})
            MERGE (b)-[r:INCURRED_BY]->(e)
            RETURN r
            """
            self.execute_cypher(rel_query, {"billing_id": billing_id, "emp_id": employee_id})

    # --- Snapshotting & State Replay ---
    
    def get_graph_state(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Extracts all nodes and relationships to represent the current state of the twin.
        """
        if not self.connected_neo4j or not self.driver:
            # Empty state fallback
            return [], []
        
        nodes_query = "MATCH (n) RETURN labels(n) as labels, id(n) as internal_id, properties(n) as props"
        rels_query = "MATCH (a)-[r]->(b) RETURN type(r) as rel_type, id(a) as source_id, id(b) as target_id, properties(r) as props, a.id as source_key, b.id as target_key"
        
        nodes = self.execute_cypher(nodes_query)
        relationships = self.execute_cypher(rels_query)
        
        return nodes, relationships

    def restore_graph_state(self, nodes: List[Dict[str, Any]], relationships: List[Dict[str, Any]]):
        """
        Clears Neo4j and loads nodes/relationships from snapshot.
        """
        if not self.connected_neo4j or not self.driver:
            return
        
        # Clear database
        self.execute_cypher("MATCH (n) DETACH DELETE n")
        
        # Re-create nodes
        for node in nodes:
            labels_str = ":".join(node["labels"])
            query = f"CREATE (n:{labels_str}) SET n = $props RETURN n"
            self.execute_cypher(query, {"props": node["props"]})
            
        # Re-create relationships
        for rel in relationships:
            query = f"""
            MATCH (a) WHERE a.id = $source_key
            MATCH (b) WHERE b.id = $target_key
            MERGE (a)-[r:{rel['rel_type']}]->(b)
            SET r = $props
            RETURN r
            """
            self.execute_cypher(query, {
                "source_key": rel["source_key"],
                "target_key": rel["target_key"],
                "props": rel["props"]
            })
        logger.info(f"Restored twin state: {len(nodes)} nodes, {len(relationships)} relations.")
