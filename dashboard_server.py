"""
AegisDX Digital Twin Dashboard API Server.

Serves the premium glassmorphic frontend UI and runs live orchestrator queries
connected to the Meta-Planner multi-agent swarm.
Architecture: §3.1 Adaptive Workspace.
"""
import os
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from services.agents.meta_planner import MetaPlanner
from services.agents.approval_gate import HumanApprovalGate
from mcp_framework.llm_provider import MockLLM

app = FastAPI(title="AegisDX Adaptive Workspace Dashboard", version="1.0.0")

# Setup framework references
llm = MockLLM()
planner = MetaPlanner(llm=llm)
gate = HumanApprovalGate()


class QueryPayload(BaseModel):
    query: str


class ApprovalPayload(BaseModel):
    request_id: str
    action: str  # "approve" or "deny"


@app.get("/", response_class=HTMLResponse)
def get_dashboard():
    dashboard_path = os.path.join(os.path.dirname(__file__), "dashboard.html")
    if not os.path.exists(dashboard_path):
        raise HTTPException(status_code=404, detail="dashboard.html template not found")
    with open(dashboard_path, "r", encoding="utf-8") as f:
        return f.read()


@app.post("/api/query")
async def run_query(payload: QueryPayload):
    """Processes natural-language queries through the Meta-Planner."""
    try:
        composed = await planner.run(payload.query)
        # Create a mock ticket for review if it contains a request to automate/scale
        ticket = None
        if any(kw in payload.query.lower() for kw in ["automate", "scale", "heal", "remediate", "change"]):
            ticket = gate.request_approval(
                description=f"Action proposal for: {payload.query}",
                proposed_changes={
                    "query": payload.query,
                    "target_env": "sandbox-twin-fork"
                }
            )

        # Compute active telemetry response variables based on query
        telemetry = {
            "pue": 1.42,
            "latency": 145,
            "savings": 24.5,
            "threat": 0.12
        }
        query_lower = payload.query.lower()
        if "automate" in query_lower or "procurement" in query_lower:
            telemetry["savings"] = 62.8
            telemetry["pue"] = 1.38
            telemetry["latency"] = 90
            telemetry["threat"] = 0.35
        elif "security" in query_lower or "threat" in query_lower or "attack" in query_lower:
            telemetry["threat"] = 0.85
            telemetry["latency"] = 180
            telemetry["savings"] = 15.0
            telemetry["pue"] = 1.48
        elif "carbon" in query_lower or "emission" in query_lower or "esg" in query_lower:
            telemetry["pue"] = 1.25
            telemetry["savings"] = 35.0
            telemetry["latency"] = 130

        return {
            "status": "success",
            "summary": "\n\n".join([f"### {s.title}\n{s.content}" for s in composed.sections]),
            "sections": [s.dict() for s in composed.sections],
            "recommendations": [r.dict() for r in composed.recommendations],
            "agents_consulted": composed.metadata.get("agents_consulted", []),
            "pending_approval": ticket,
            "telemetry": telemetry
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/approvals")
def list_approvals():
    """Lists current pending and resolved approvals."""
    return gate.get_all_tickets()


@app.post("/api/approve")
def handle_approval(payload: ApprovalPayload):
    """Triggers approval or denial for a ticket."""
    if payload.action == "approve":
        success = gate.approve_ticket(payload.request_id)
    else:
        success = gate.deny_ticket(payload.request_id)

    if not success:
        raise HTTPException(status_code=404, detail="Request ticket not found")
    return {"status": "success", "ticket": gate.get_ticket(payload.request_id)}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
