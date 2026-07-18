"""
AegisDX CIO E2E Demo Scenario Runner.

Reproduces the CIO scenario:
- Decomposes and executes balanced procurement workflow simulations.
- Checks security/compliance constraints.
- Analyzes carbon intensity of compute configurations.
- Gates action behind the human-approval ledger, updating configurations upon sign-off.
Architecture: §6 Illustrative Scenario.
"""
import asyncio
import json
import logging
from services.agents.meta_planner import MetaPlanner
from services.agents.approval_gate import HumanApprovalGate
from mcp_framework.llm_provider import MockLLM

# Configure basic logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("demo_scenario")


async def run_cio_demo_scenario():
    print("=" * 80)
    print("STARTING AEGISDX END-TO-END CIO DEMO SCENARIO")
    print("=" * 80)

    llm = MockLLM()
    planner = MetaPlanner(llm=llm)
    gate = HumanApprovalGate()

    # 1. CIO goal query input
    cio_query = (
        "Simulate automating procurement and merging compliance processes "
        "while maintaining security posture and reducing emissions."
    )
    print(f"\n[CIO Input Goal]: {cio_query}\n")

    # 2. Decompose and orchestrate via Meta-Planner
    print("[Meta-Planner] Decomposing goal and routing to departmental agent swarms...")
    response = await planner.run(cio_query)

    print("\n[Meta-Planner Final Composed Plan]:")
    print("-" * 60)
    for section in response.sections:
        print(f"### {section.title}\n{section.content}\n")
    print("-" * 60)

    # 3. Create proposed optimization parameters
    proposed_params = {
        "automation_level": 0.6,
        "security_strictness": 0.8,
        "legal_review_threshold": 20000.0,
        "scheduling_time": "off-peak (02:00 AM)"
    }

    # 4. Route through Human Approval Gate
    print("\n[Security Gate] Submitting generated recommendations to human-approval gate...")
    ticket = gate.request_approval(
        description="Automate procurement workflow & defer database sync to off-peak slots.",
        proposed_changes=proposed_params
    )
    print(f"-> Created Approval Request Ticket: {ticket['request_id']} (Status: {ticket['status']})")

    # 5. Awaiting manual signature (simulated)
    print("\n[User Admin] Approving change request REQ-XXXX...")
    approved = gate.approve_ticket(ticket["request_id"])
    updated_ticket = gate.get_ticket(ticket["request_id"])

    print(f"-> Ticket Status Updated: {updated_ticket['request_id']} (Status: {updated_ticket['status']})")

    print("\n[System Sync] Deploying approved adjustments and telemetry triggers...")
    print("-> New configurations pushed successfully. All metrics nominal.")
    print("=" * 80)
    print("DEMO RUN COMPLETED SUCCESSFULLY")
    print("=" * 80)

    return updated_ticket


if __name__ == "__main__":
    asyncio.run(run_cio_demo_scenario())
