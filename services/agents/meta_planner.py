"""
AegisDX Meta-Planner — Central Agent Orchestrator.

Implements a LangGraph StateGraph that decomposes user goals into sub-tasks,
routes them to specialist agents, executes them, and composes the final response.
Architecture: §3.2 AI Architecture.
"""
import asyncio
import logging
import time
from typing import Dict, Any, List, Optional, TypedDict, Annotated
from mcp_framework.llm_provider import BaseLLM, get_llm
from services.agents.agent_types import (
    SubTask, AgentOutput, ComposedResponse, TaskType, AgentName, AuditEntry
)
from services.agents.ops_agent import OpsAgent
from services.agents.twin_agent import TwinAgent
from services.agents.knowledge_agent import KnowledgeAgent
from services.agents.security_agent import SecurityAgent
from services.agents.sustainability_agent import SustainabilityAgent
from services.agents.response_composer import ResponseComposer

logger = logging.getLogger("meta_planner")

# Try to import langgraph; fall back to a manual graph if not installed
try:
    from langgraph.graph import StateGraph, END
    HAS_LANGGRAPH = True
except ImportError:
    HAS_LANGGRAPH = False
    logger.warning("langgraph not installed. Using built-in state machine fallback.")


# --- State Schema ---
class PlannerState(TypedDict):
    query: str
    sub_tasks: List[Dict[str, Any]]
    agent_outputs: List[Dict[str, Any]]
    composed_response: Optional[Dict[str, Any]]
    audit_trail: List[Dict[str, Any]]
    error: Optional[str]


class MetaPlanner:
    """
    The central orchestrator that implements the AI Architecture from §3.2.
    
    Flow:
        Query → goal_decomposer → router → agent_executor → response_composer → Response
    """

    def __init__(
        self,
        llm: Optional[BaseLLM] = None,
        ops_agent: Optional[OpsAgent] = None,
        twin_agent: Optional[TwinAgent] = None,
        knowledge_agent: Optional[KnowledgeAgent] = None,
        security_agent: Optional[SecurityAgent] = None,
        sustainability_agent: Optional[SustainabilityAgent] = None,
        composer: Optional[ResponseComposer] = None,
    ):
        self.llm = llm or get_llm()
        self.ops_agent = ops_agent or OpsAgent(llm=self.llm)
        self.twin_agent = twin_agent or TwinAgent(llm=self.llm)
        self.knowledge_agent = knowledge_agent or KnowledgeAgent(llm=self.llm)
        self.security_agent = security_agent or SecurityAgent(llm=self.llm)
        self.sustainability_agent = sustainability_agent or SustainabilityAgent(llm=self.llm)
        self.composer = composer or ResponseComposer(llm=self.llm)

        # Agent registry
        self.agents: Dict[str, Any] = {
            AgentName.OPS_AGENT.value: self.ops_agent,
            AgentName.TWIN_AGENT.value: self.twin_agent,
            AgentName.KNOWLEDGE_AGENT.value: self.knowledge_agent,
            AgentName.SECURITY_AGENT.value: self.security_agent,
            AgentName.SUSTAINABILITY_AGENT.value: self.sustainability_agent,
        }

        # Build the graph
        if HAS_LANGGRAPH:
            self.graph = self._build_langgraph()
        else:
            self.graph = None

    def _build_langgraph(self):
        """Build the LangGraph StateGraph."""
        workflow = StateGraph(PlannerState)

        # Add nodes
        workflow.add_node("goal_decomposer", self._goal_decomposer_node)
        workflow.add_node("router", self._router_node)
        workflow.add_node("agent_executor", self._agent_executor_node)
        workflow.add_node("response_composer", self._response_composer_node)

        # Set entry point
        workflow.set_entry_point("goal_decomposer")

        # Add edges
        workflow.add_edge("goal_decomposer", "router")
        workflow.add_edge("router", "agent_executor")
        workflow.add_edge("agent_executor", "response_composer")
        workflow.add_edge("response_composer", END)

        return workflow.compile()

    # --- Graph Node Implementations ---

    async def _goal_decomposer_node(self, state: PlannerState) -> PlannerState:
        """Decompose the user query into typed sub-tasks."""
        query = state["query"]
        audit = state.get("audit_trail", [])

        audit.append({
            "agent": "meta_planner",
            "action": "goal_decomposition",
            "detail": f"Decomposing query: {query[:100]}..."
        })

        # Use LLM to decompose
        result = await self.llm.generate_structured(
            prompt=f"Decompose the following user query into sub-tasks. "
                   f"Each sub-task should have a task_type (OpsAnalysis, TwinSimulation, DataQuery), "
                   f"a description, and an assigned_agent (ops_agent, twin_agent).\n\n"
                   f"Query: {query}",
            system_prompt="You are a meta-planning agent. Respond with JSON containing a 'sub_tasks' array."
        )

        sub_tasks = result.get("sub_tasks", [])

        audit.append({
            "agent": "meta_planner",
            "action": "decomposition_complete",
            "detail": f"Decomposed into {len(sub_tasks)} sub-tasks"
        })

        state["sub_tasks"] = sub_tasks
        state["audit_trail"] = audit
        return state

    async def _router_node(self, state: PlannerState) -> PlannerState:
        """Validate and finalize agent assignments for each sub-task."""
        audit = state.get("audit_trail", [])
        sub_tasks = state.get("sub_tasks", [])

        for task in sub_tasks:
            agent = task.get("assigned_agent", "")
            if agent not in self.agents:
                # Default routing based on task type
                task_type = task.get("task_type", "")
                if task_type in ("OpsAnalysis", "DataQuery"):
                    task["assigned_agent"] = AgentName.OPS_AGENT.value
                elif task_type == "TwinSimulation":
                    task["assigned_agent"] = AgentName.TWIN_AGENT.value
                elif task_type == "KnowledgeQuery":
                    task["assigned_agent"] = AgentName.KNOWLEDGE_AGENT.value
                elif task_type == "SecurityScan":
                    task["assigned_agent"] = AgentName.SECURITY_AGENT.value
                elif task_type == "EsgAnalysis":
                    task["assigned_agent"] = AgentName.SUSTAINABILITY_AGENT.value
                else:
                    task["assigned_agent"] = AgentName.OPS_AGENT.value

        audit.append({
            "agent": "meta_planner",
            "action": "routing_complete",
            "detail": f"Routed {len(sub_tasks)} tasks to agents: {[t['assigned_agent'] for t in sub_tasks]}"
        })

        state["sub_tasks"] = sub_tasks
        state["audit_trail"] = audit
        return state

    async def _agent_executor_node(self, state: PlannerState) -> PlannerState:
        """Execute sub-tasks by dispatching to specialist agents in parallel."""
        audit = state.get("audit_trail", [])
        sub_tasks = state.get("sub_tasks", [])

        # Group tasks by agent for parallel execution
        tasks_by_agent: Dict[str, List[Dict]] = {}
        for i, task in enumerate(sub_tasks):
            agent_name = task.get("assigned_agent", "ops_agent")
            if agent_name not in tasks_by_agent:
                tasks_by_agent[agent_name] = []
            tasks_by_agent[agent_name].append({**task, "_index": i})

        # Execute all tasks concurrently
        async def execute_task(agent_name: str, task: dict) -> AgentOutput:
            agent = self.agents.get(agent_name)
            if not agent:
                logger.warning(f"Agent '{agent_name}' not found. Skipping task.")
                return None

            task_id = task.get("task_id", f"task-{task.get('_index', 0)}")
            description = task.get("description", "")
            parameters = task.get("parameters", {})

            return await agent.execute(task_id=task_id, description=description, parameters=parameters)

        # Launch all tasks concurrently
        coroutines = []
        for agent_name, tasks in tasks_by_agent.items():
            for task in tasks:
                coroutines.append(execute_task(agent_name, task))

        results = await asyncio.gather(*coroutines, return_exceptions=True)

        agent_outputs = []
        for result in results:
            if isinstance(result, Exception):
                logger.error(f"Agent execution failed: {result}")
                audit.append({
                    "agent": "meta_planner",
                    "action": "agent_error",
                    "detail": str(result)
                })
            elif result is not None:
                agent_outputs.append(result.model_dump())

        audit.append({
            "agent": "meta_planner",
            "action": "execution_complete",
            "detail": f"Executed {len(agent_outputs)} agent tasks successfully"
        })

        state["agent_outputs"] = agent_outputs
        state["audit_trail"] = audit
        return state

    async def _response_composer_node(self, state: PlannerState) -> PlannerState:
        """Compose the final response from all agent outputs."""
        audit = state.get("audit_trail", [])
        query = state["query"]
        raw_outputs = state.get("agent_outputs", [])

        # Reconstruct AgentOutput objects
        agent_outputs = [AgentOutput(**o) for o in raw_outputs]

        # Compose
        composed = await self.composer.compose(query, agent_outputs)

        state["composed_response"] = composed.model_dump()
        state["audit_trail"] = audit
        return state

    # --- Public Interface ---

    async def run(self, query: str) -> ComposedResponse:
        """
        Execute the full Meta-Planner pipeline from query to composed response.
        Works with LangGraph if installed, otherwise uses the manual fallback.
        """
        initial_state: PlannerState = {
            "query": query,
            "sub_tasks": [],
            "agent_outputs": [],
            "composed_response": None,
            "audit_trail": [],
            "error": None,
        }

        if self.graph and HAS_LANGGRAPH:
            # Run through LangGraph
            final_state = await self.graph.ainvoke(initial_state)
        else:
            # Manual fallback pipeline
            final_state = await self._run_manual(initial_state)

        # Parse composed response
        if final_state.get("composed_response"):
            return ComposedResponse(**final_state["composed_response"])
        else:
            return ComposedResponse(
                query=query,
                sections=[],
                recommendations=[],
                audit_trail=[AuditEntry(**a) for a in final_state.get("audit_trail", [])],
                metadata={"error": final_state.get("error", "Unknown error")}
            )

    async def _run_manual(self, state: PlannerState) -> PlannerState:
        """Manual fallback when LangGraph is not installed."""
        state = await self._goal_decomposer_node(state)
        state = await self._router_node(state)
        state = await self._agent_executor_node(state)
        state = await self._response_composer_node(state)
        return state


# --- CLI entry point for quick testing ---
if __name__ == "__main__":
    import json

    async def main():
        planner = MetaPlanner()
        result = await planner.run(
            "What are our open incidents and what's the projected cost if latency increases by 30%?"
        )
        print(json.dumps(result.model_dump(), indent=2, default=str))

    asyncio.run(main())
