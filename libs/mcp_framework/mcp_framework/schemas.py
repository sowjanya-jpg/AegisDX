import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field

class EventEnvelope(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    event_type: str
    source: str
    payload: Dict[str, Any]

# Payload Schemas for ITSM
class TicketCreatedPayload(BaseModel):
    ticket_id: str
    title: str
    status: str
    severity: str
    assignee_id: Optional[str] = None
    description: str

class TicketUpdatedPayload(BaseModel):
    ticket_id: str
    title: str
    status: str
    severity: str
    assignee_id: Optional[str] = None
    description: str
    previous_status: str

# Payload Schemas for HRIS
class EmployeeOnboardedPayload(BaseModel):
    employee_id: str
    name: str
    department: str
    email: str
    role: str

class EmployeeTerminatedPayload(BaseModel):
    employee_id: str
    name: str
    department: str
    email: str
    termination_date: str

# Payload Schemas for Billing
class CostAnomalyDetectedPayload(BaseModel):
    service_name: str
    average_cost: float
    current_cost: float
    ratio: float

class DailyCostLimitExceededPayload(BaseModel):
    limit: float
    actual_cost: float
    date: str
