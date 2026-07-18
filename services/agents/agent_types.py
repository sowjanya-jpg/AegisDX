"""
AegisDX Shared Agent Type Definitions.

Pydantic models used across the Meta-Planner, specialist agents, and Response Composer.
"""
from typing import List, Optional, Dict, Any
from enum import Enum
from pydantic import BaseModel, Field
import uuid
from datetime import datetime, timezone


class TaskType(str, Enum):
    OPS_ANALYSIS = "OpsAnalysis"
    TWIN_SIMULATION = "TwinSimulation"
    DATA_QUERY = "DataQuery"
    SECURITY_SCAN = "SecurityScan"
    KNOWLEDGE_QUERY = "KnowledgeQuery"
    ESG_ANALYSIS = "EsgAnalysis"


class AgentName(str, Enum):
    OPS_AGENT = "ops_agent"
    TWIN_AGENT = "twin_agent"
    SECURITY_AGENT = "security_agent"
    KNOWLEDGE_AGENT = "knowledge_agent"
    SUSTAINABILITY_AGENT = "sustainability_agent"


class SubTask(BaseModel):
    """A decomposed unit of work assigned to a specialist agent."""
    task_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    task_type: TaskType
    description: str
    assigned_agent: AgentName
    parameters: Dict[str, Any] = Field(default_factory=dict)


class SourceReference(BaseModel):
    """Traces a claim back to the agent and tool call that produced it."""
    agent: str
    tool: Optional[str] = None
    detail: str


class Finding(BaseModel):
    """A single finding or observation from an agent."""
    title: str
    description: str
    severity: Optional[str] = None
    confidence: float = Field(ge=0.0, le=1.0)
    sources: List[SourceReference] = Field(default_factory=list)


class Recommendation(BaseModel):
    """A recommended action from an agent."""
    action: str
    priority: str = "MEDIUM"  # LOW, MEDIUM, HIGH, CRITICAL
    rationale: str
    sources: List[SourceReference] = Field(default_factory=list)


class AgentOutput(BaseModel):
    """Structured output from a specialist agent."""
    agent_name: str
    task_id: str
    task_type: TaskType
    findings: List[Finding] = Field(default_factory=list)
    recommendations: List[Recommendation] = Field(default_factory=list)
    raw_response: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    execution_time_ms: float = 0.0


class ComposedSection(BaseModel):
    """A section in the final composed response."""
    title: str
    content: str
    sources: List[SourceReference] = Field(default_factory=list)


class AuditEntry(BaseModel):
    """An entry in the audit trail tracking agent execution."""
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    agent: str
    action: str
    detail: str


class ComposedResponse(BaseModel):
    """The final merged response from the Response Composer."""
    query: str
    sections: List[ComposedSection] = Field(default_factory=list)
    recommendations: List[Recommendation] = Field(default_factory=list)
    audit_trail: List[AuditEntry] = Field(default_factory=list)
    agent_outputs: List[AgentOutput] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
