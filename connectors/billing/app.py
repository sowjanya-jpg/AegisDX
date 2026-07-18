import os
from typing import List
import uvicorn
import strawberry
from strawberry.fastapi import GraphQLRouter
from mcp_framework import MCPConnector

# --- Mock Database ---
mock_billing_items = {
    "BILL-001": {
        "id": "BILL-001",
        "service_name": "AWS EC2",
        "cost": 1500.50,
        "date": "2026-07-15"
    },
    "BILL-002": {
        "id": "BILL-002",
        "service_name": "AWS RDS",
        "cost": 850.00,
        "date": "2026-07-15"
    },
    "BILL-003": {
        "id": "BILL-003",
        "service_name": "OpenAI API",
        "cost": 12000.00,
        "date": "2026-07-15"
    }
}

# --- MCP Connector Setup ---
kafka_bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "")
connector = MCPConnector(
    name="billing-connector",
    description="Cloud Billing and Cost Management Connector",
    kafka_bootstrap=kafka_bootstrap
)

# --- GraphQL Federation Schema ---
@strawberry.federation.type(keys=["id"])
class Employee:
    id: strawberry.ID

    @strawberry.field
    async def cloud_spend(self) -> float:
        # Mock spend attributed to employees (e.g. EC2 instances tagged by assignee)
        spend_mapping = {
            "EMP-001": 2350.50, # sum of BILL-001 and BILL-002
            "EMP-002": 0.0
        }
        return spend_mapping.get(str(self.id), 0.0)

@strawberry.type
class BillingItem:
    id: strawberry.ID
    service_name: str
    cost: float
    date: str

@strawberry.type
class Query:
    @strawberry.field
    def billing_items(self) -> List[BillingItem]:
        return [
            BillingItem(
                id=b["id"],
                service_name=b["service_name"],
                cost=b["cost"],
                date=b["date"]
            ) for b in mock_billing_items.values()
        ]

    @strawberry.field
    def daily_total(self, date: str) -> float:
        return sum(b["cost"] for b in mock_billing_items.values() if b["date"] == date)

@strawberry.type
class Mutation:
    @strawberry.mutation
    async def report_cost_anomaly(
        self,
        service_name: str,
        average_cost: float,
        current_cost: float
    ) -> bool:
        ratio = current_cost / average_cost if average_cost > 0 else 0.0
        await connector.publish_event(
            topic="billing-events",
            event_type="CostAnomalyDetected",
            payload={
                "service_name": service_name,
                "average_cost": average_cost,
                "current_cost": current_cost,
                "ratio": ratio
            }
        )
        return True

    @strawberry.mutation
    async def trigger_daily_limit_exceeded(
        self,
        limit: float,
        actual_cost: float,
        date: str
    ) -> bool:
        await connector.publish_event(
            topic="billing-events",
            event_type="DailyCostLimitExceeded",
            payload={
                "limit": limit,
                "actual_cost": actual_cost,
                "date": date
            }
        )
        return True

schema = strawberry.federation.Schema(
    query=Query,
    mutation=Mutation,
    types=[Employee, BillingItem]
)

# Route strawberry to /graphql
graphql_app = GraphQLRouter(schema)
connector.app.include_router(graphql_app, prefix="/graphql")

# --- Register MCP Tools ---
@connector.register_tool(
    name="get_billing_summary",
    description="Get daily summary of cloud expenditure",
    parameters={"type": "object", "properties": {}}
)
def get_billing_summary_tool():
    return list(mock_billing_items.values())

@connector.register_tool(
    name="report_cost_anomaly",
    description="Report a billing cost anomaly to the event mesh",
    parameters={
        "type": "object",
        "properties": {
            "service_name": {"type": "string", "description": "Cloud service name"},
            "average_cost": {"type": "number", "description": "Normal daily cost baseline"},
            "current_cost": {"type": "number", "description": "Observed cost"}
        },
        "required": ["service_name", "average_cost", "current_cost"]
    }
)
async def report_cost_anomaly_tool(service_name: str, average_cost: float, current_cost: float):
    ratio = current_cost / average_cost if average_cost > 0 else 0.0
    await connector.publish_event(
        topic="billing-events",
        event_type="CostAnomalyDetected",
        payload={
            "service_name": service_name,
            "average_cost": average_cost,
            "current_cost": current_cost,
            "ratio": ratio
        }
    )
    return {
        "status": "anomaly_reported",
        "service_name": service_name,
        "ratio": ratio
    }

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8003))
    uvicorn.run(connector.app, host="0.0.0.0", port=port)
