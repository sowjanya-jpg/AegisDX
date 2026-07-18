import os
from typing import List, Optional
import uvicorn
import strawberry
from strawberry.fastapi import GraphQLRouter
from mcp_framework import MCPConnector

# --- Mock Database ---
mock_incidents = {
    "INC-101": {
        "id": "INC-101",
        "title": "Kafka cluster connection timeout",
        "description": "High latency in Kafka consumer connection setup.",
        "status": "OPEN",
        "severity": "HIGH",
        "assignee_id": "EMP-001"
    },
    "INC-102": {
        "id": "INC-102",
        "title": "Kong gateway routing error",
        "description": "SSL handshake failure to subgraphs.",
        "status": "RESOLVED",
        "severity": "CRITICAL",
        "assignee_id": "EMP-002"
    }
}

mock_changes = {
    "CHG-201": {
        "id": "CHG-201",
        "title": "Upgrade Kong to v3.4",
        "status": "APPROVED",
        "risk_level": "LOW"
    }
}

# --- MCP Connector Setup ---
kafka_bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "")
connector = MCPConnector(
    name="itsm-connector",
    description="IT Service Management Connector",
    kafka_bootstrap=kafka_bootstrap
)

# --- GraphQL Federation Schema ---
@strawberry.federation.type(keys=["id"])
class Employee:
    id: strawberry.ID
    
    @strawberry.field
    async def incidents(self) -> List["Incident"]:
        return [
            Incident(
                id=inc["id"],
                title=inc["title"],
                description=inc["description"],
                status=inc["status"],
                severity=inc["severity"],
                assignee_id=inc["assignee_id"]
            )
            for inc in mock_incidents.values()
            if inc["assignee_id"] == self.id
        ]

@strawberry.type
class Incident:
    id: strawberry.ID
    title: str
    description: str
    status: str
    severity: str
    assignee_id: Optional[str]
    
    @strawberry.field
    def assignee(self) -> Optional[Employee]:
        if not self.assignee_id:
            return None
        return Employee(id=strawberry.ID(self.assignee_id))

@strawberry.type
class ChangeRequest:
    id: strawberry.ID
    title: str
    status: str
    risk_level: str

@strawberry.type
class Query:
    @strawberry.field
    def incidents(self) -> List[Incident]:
        return [Incident(**inc) for inc in mock_incidents.values()]

    @strawberry.field
    def incident(self, id: strawberry.ID) -> Optional[Incident]:
        inc = mock_incidents.get(id)
        return Incident(**inc) if inc else None

    @strawberry.field
    def change_requests(self) -> List[ChangeRequest]:
        return [
            ChangeRequest(
                id=chg["id"],
                title=chg["title"],
                status=chg["status"],
                risk_level=chg["risk_level"]
            )
            for chg in mock_changes.values()
        ]

@strawberry.type
class Mutation:
    @strawberry.mutation
    async def create_incident(
        self,
        title: str,
        description: str,
        severity: str,
        assignee_id: Optional[str] = None
    ) -> Incident:
        inc_id = f"INC-{len(mock_incidents) + 101}"
        inc_data = {
            "id": inc_id,
            "title": title,
            "description": description,
            "status": "OPEN",
            "severity": severity,
            "assignee_id": assignee_id
        }
        mock_incidents[inc_id] = inc_data
        
        # Publish Kafka Event
        await connector.publish_event(
            topic="itsm-events",
            event_type="TicketCreated",
            payload={
                "ticket_id": inc_id,
                "title": title,
                "status": "OPEN",
                "severity": severity,
                "assignee_id": assignee_id,
                "description": description
            }
        )
        return Incident(**inc_data)

    @strawberry.mutation
    async def update_incident_status(self, id: strawberry.ID, status: str) -> Optional[Incident]:
        if id not in mock_incidents:
            return None
        
        inc_data = mock_incidents[id]
        prev_status = inc_data["status"]
        inc_data["status"] = status
        
        # Publish Kafka Event
        await connector.publish_event(
            topic="itsm-events",
            event_type="TicketUpdated",
            payload={
                "ticket_id": str(id),
                "title": inc_data["title"],
                "status": status,
                "severity": inc_data["severity"],
                "assignee_id": inc_data["assignee_id"],
                "description": inc_data["description"],
                "previous_status": prev_status
            }
        )
        return Incident(**inc_data)

schema = strawberry.federation.Schema(
    query=Query,
    mutation=Mutation,
    types=[Employee, Incident, ChangeRequest]
)

# Route strawberry to /graphql
graphql_app = GraphQLRouter(schema)
connector.app.include_router(graphql_app, prefix="/graphql")

# --- Register MCP Tools ---
@connector.register_tool(
    name="get_incidents",
    description="List all active ITSM incidents",
    parameters={"type": "object", "properties": {}}
)
def get_incidents_tool():
    return list(mock_incidents.values())

@connector.register_tool(
    name="create_incident",
    description="Create a new ITSM incident",
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Title of incident"},
            "description": {"type": "string", "description": "Detailed description"},
            "severity": {"type": "string", "enum": ["LOW", "MEDIUM", "HIGH", "CRITICAL"]},
            "assignee_id": {"type": "string", "description": "Optional employee assignee ID"}
        },
        "required": ["title", "description", "severity"]
    }
)
async def create_incident_tool(title: str, description: str, severity: str, assignee_id: Optional[str] = None):
    inc_id = f"INC-{len(mock_incidents) + 101}"
    inc_data = {
        "id": inc_id,
        "title": title,
        "description": description,
        "status": "OPEN",
        "severity": severity,
        "assignee_id": assignee_id
    }
    mock_incidents[inc_id] = inc_data
    await connector.publish_event(
        topic="itsm-events",
        event_type="TicketCreated",
        payload={
            "ticket_id": inc_id,
            "title": title,
            "status": "OPEN",
            "severity": severity,
            "assignee_id": assignee_id,
            "description": description
        }
    )
    return inc_data

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8001))
    uvicorn.run(connector.app, host="0.0.0.0", port=port)
