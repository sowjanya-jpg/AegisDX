import os
from typing import List, Optional
import uvicorn
import strawberry
from strawberry.fastapi import GraphQLRouter
from mcp_framework import MCPConnector

# --- Mock Database ---
mock_employees = {
    "EMP-001": {
        "id": "EMP-001",
        "name": "Alice Smith",
        "department": "IT Operations",
        "email": "alice.smith@aegisdx.com",
        "role": "Senior DevOps Engineer"
    },
    "EMP-002": {
        "id": "EMP-002",
        "name": "Bob Jones",
        "department": "Security Operations",
        "email": "bob.jones@aegisdx.com",
        "role": "Security Analyst"
    }
}

# --- MCP Connector Setup ---
kafka_bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "")
connector = MCPConnector(
    name="hris-connector",
    description="Human Resources Information System Connector",
    kafka_bootstrap=kafka_bootstrap
)

# --- GraphQL Federation Schema ---
@strawberry.federation.type(keys=["id"])
class Employee:
    id: strawberry.ID
    name: str
    department: str
    email: str
    role: str

    @classmethod
    async def resolve_reference(cls, id: strawberry.ID) -> Optional["Employee"]:
        emp = mock_employees.get(str(id))
        if emp:
            return cls(**emp)
        return None

@strawberry.type
class Query:
    @strawberry.field
    def employees(self) -> List[Employee]:
        return [Employee(**emp) for emp in mock_employees.values()]

    @strawberry.field
    def employee(self, id: strawberry.ID) -> Optional[Employee]:
        emp = mock_employees.get(str(id))
        return Employee(**emp) if emp else None

@strawberry.type
class Mutation:
    @strawberry.mutation
    async def onboard_employee(
        self,
        name: str,
        department: str,
        email: str,
        role: str
    ) -> Employee:
        emp_id = f"EMP-{len(mock_employees) + 1:03d}"
        emp_data = {
            "id": emp_id,
            "name": name,
            "department": department,
            "email": email,
            "role": role
        }
        mock_employees[emp_id] = emp_data
        
        # Publish Kafka Event
        await connector.publish_event(
            topic="hris-events",
            event_type="EmployeeOnboarded",
            payload={
                "employee_id": emp_id,
                "name": name,
                "department": department,
                "email": email,
                "role": role
            }
        )
        return Employee(**emp_data)

schema = strawberry.federation.Schema(
    query=Query,
    mutation=Mutation,
    types=[Employee]
)

# Route strawberry to /graphql
graphql_app = GraphQLRouter(schema)
connector.app.include_router(graphql_app, prefix="/graphql")

# --- Register MCP Tools ---
@connector.register_tool(
    name="get_employees",
    description="Retrieve all employees and details",
    parameters={"type": "object", "properties": {}}
)
def get_employees_tool():
    return list(mock_employees.values())

@connector.register_tool(
    name="onboard_employee",
    description="Onboard a new employee",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Employee full name"},
            "department": {"type": "string", "description": "Assigned department"},
            "email": {"type": "string", "description": "Company email address"},
            "role": {"type": "string", "description": "Job title/role"}
        },
        "required": ["name", "department", "email", "role"]
    }
)
async def onboard_employee_tool(name: str, department: str, email: str, role: str):
    emp_id = f"EMP-{len(mock_employees) + 1:03d}"
    emp_data = {
        "id": emp_id,
        "name": name,
        "department": department,
        "email": email,
        "role": role
    }
    mock_employees[emp_id] = emp_data
    await connector.publish_event(
        topic="hris-events",
        event_type="EmployeeOnboarded",
        payload={
            "employee_id": emp_id,
            "name": name,
            "department": department,
            "email": email,
            "role": role
        }
    )
    return emp_data

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8002))
    uvicorn.run(connector.app, host="0.0.0.0", port=port)
