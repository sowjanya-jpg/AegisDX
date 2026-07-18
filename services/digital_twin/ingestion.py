import os
import json
import asyncio
import logging
from typing import Optional
from fastapi import FastAPI, HTTPException
import uvicorn
from aiokafka import AIOKafkaConsumer
from mcp_framework.twin_client import DigitalTwinClient

logger = logging.getLogger("twin_ingestion")
logging.basicConfig(level=logging.INFO)

app = FastAPI(title="AegisDX Digital Twin Ingestion Service", version="0.1.0")

# Initialize DB Client
neo4j_uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
neo4j_user = os.getenv("NEO4J_USER", "neo4j")
neo4j_pass = os.getenv("NEO4J_PASSWORD", "neo4j-secure-auth-token-2026")
qdrant_host = os.getenv("QDRANT_HOST", "localhost")
qdrant_port = int(os.getenv("QDRANT_PORT", 6333))

twin_client = DigitalTwinClient(
    neo4j_uri=neo4j_uri,
    neo4j_user=neo4j_user,
    neo4j_password=neo4j_pass,
    qdrant_host=qdrant_host,
    qdrant_port=qdrant_port
)

# Active background consumer task
consumer_task = None
SNAPSHOT_DIR = "./twin_snapshots"

# Ensure snapshot directory exists
os.makedirs(SNAPSHOT_DIR, exist_ok=True)

async def consume_events():
    bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "")
    if not bootstrap_servers:
        logger.warning("KAFKA_BOOTSTRAP_SERVERS not set. Ingestion Kafka listener will not start.")
        return

    logger.info(f"Starting Kafka event consumer for digital twin on: {bootstrap_servers}...")
    topics = ["itsm-events", "hris-events", "billing-events"]
    
    try:
        consumer = AIOKafkaConsumer(
            *topics,
            bootstrap_servers=bootstrap_servers,
            group_id="digital-twin-ingestion",
            auto_offset_reset="earliest"
        )
        await consumer.start()
        logger.info(f"Kafka Consumer started. Subscribed to topics: {topics}")
        
        try:
            async for msg in consumer:
                event_data = json.loads(msg.value.decode("utf-8"))
                event_type = event_data.get("event_type")
                payload = event_data.get("payload", {})
                logger.info(f"Ingesting event '{event_type}' from topic '{msg.topic}'")
                
                # Process events
                if event_type in ["TicketCreated", "TicketUpdated"]:
                    twin_client.upsert_incident(
                        incident_id=payload.get("ticket_id"),
                        title=payload.get("title"),
                        description=payload.get("description", ""),
                        status=payload.get("status"),
                        severity=payload.get("severity"),
                        assignee_id=payload.get("assignee_id")
                    )
                elif event_type == "EmployeeOnboarded":
                    twin_client.upsert_employee(
                        employee_id=payload.get("employee_id"),
                        name=payload.get("name"),
                        department=payload.get("department"),
                        role=payload.get("role"),
                        email=payload.get("email")
                    )
                elif event_type == "CostAnomalyDetected":
                    # Generate item ID based on service + time
                    service_name = payload.get("service_name")
                    cost = payload.get("current_cost")
                    billing_id = f"ANOMALY-{service_name.upper().replace(' ', '_')}-{event_data.get('event_id')[:8]}"
                    twin_client.upsert_billing_item(
                        billing_id=billing_id,
                        service_name=service_name,
                        cost=cost,
                        date=event_data.get("timestamp")[:10]
                    )
                else:
                    logger.warning(f"Unhandled event type: {event_type}")
                    
        finally:
            await consumer.stop()
            
    except Exception as e:
        logger.error(f"Error in Kafka consumer loop: {e}", exc_info=True)

@app.on_event("startup")
async def startup():
    global consumer_task
    twin_client.connect()
    consumer_task = asyncio.create_task(consume_events())

@app.on_event("shutdown")
async def shutdown():
    global consumer_task
    if consumer_task:
        consumer_task.cancel()
        try:
            await consumer_task
        except asyncio.CancelledError:
            pass
    twin_client.close()

# --- HTTP Endpoints for Ingestion & Snapshotting ---

@app.get("/health")
def health():
    return {
        "status": "healthy",
        "neo4j_connected": twin_client.connected_neo4j,
        "qdrant_connected": twin_client.connected_qdrant
    }

@app.post("/snapshot/save")
def save_snapshot(filename: str = "snapshot_latest.json"):
    """
    Saves the current Neo4j graph state to a local JSON file.
    """
    if not twin_client.connected_neo4j:
        raise HTTPException(status_code=500, detail="Neo4j is not connected. Cannot take snapshot.")
        
    try:
        nodes, relationships = twin_client.get_graph_state()
        snapshot = {
            "nodes": nodes,
            "relationships": relationships
        }
        filepath = os.path.join(SNAPSHOT_DIR, filename)
        with open(filepath, "w") as f:
            json.dump(snapshot, f, indent=2)
            
        logger.info(f"Saved twin snapshot to {filepath}")
        return {
            "status": "success",
            "filepath": filepath,
            "nodes_count": len(nodes),
            "relationships_count": len(relationships)
        }
    except Exception as e:
        logger.error(f"Failed to save snapshot: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/snapshot/restore")
def restore_snapshot(filename: str = "snapshot_latest.json"):
    """
    Clears Neo4j and restores state from the local snapshot file.
    """
    if not twin_client.connected_neo4j:
        raise HTTPException(status_code=500, detail="Neo4j is not connected. Cannot restore snapshot.")
        
    filepath = os.path.join(SNAPSHOT_DIR, filename)
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail=f"Snapshot file {filename} not found.")
        
    try:
        with open(filepath, "r") as f:
            snapshot = json.load(f)
            
        nodes = snapshot.get("nodes", [])
        relationships = snapshot.get("relationships", [])
        
        twin_client.restore_graph_state(nodes, relationships)
        return {
            "status": "success",
            "message": "Twin state successfully restored",
            "nodes_restored": len(nodes),
            "relationships_restored": len(relationships)
        }
    except Exception as e:
        logger.error(f"Failed to restore snapshot: {e}")
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8010))
    uvicorn.run(app, host="0.0.0.0", port=port)
