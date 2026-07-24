"""Stable, idempotent evaluation fixtures for the current runtime inventory."""

from typing import Any

from app.agents.router import SkillRouter
from app.dev.defaults import SKILL_DEFAULTS
from app.policies.tool_policies import ALL_TOOLS

CUSTOMERS = ["Client X", "Client Y", "Client Z"]

PROMPTS: dict[str, list[str]] = {
    "customer_escalation_summary": [
        "Create an escalation summary for {customer}",
        "Summarize escalation risk for {customer}",
        "Review the escalation context for {customer}",
        "Give me the current escalation status for {customer}",
        "Prepare an escalation summary for {customer}",
        "Review escalation risk at {customer}",
        "Show escalation details for {customer}",
        "Escalation overview for {customer}",
        "Summarize the active escalation for {customer}",
        "What is driving the escalation at {customer}?",
    ],
    "customer_360": [
        "Show the Customer 360 view for {customer}",
        "Open the full profile for {customer}",
        "Give me a 360 view of {customer}",
        "Show the customer profile for {customer}",
        "I need the full profile for {customer}",
        "Customer 360 for {customer}",
        "Pull the full profile of {customer}",
        "Show the full profile and account context for {customer}",
        "Display {customer}'s customer profile",
        "Give me the customer profile for {customer}",
    ],
    "executive_briefing": [
        "Prepare an executive briefing for {customer}",
        "Create talking points for {customer}",
        "Give me a meeting brief for {customer}",
        "Executive brief for {customer}",
        "Prepare leadership talking points for {customer}",
        "Help me prepare for a check-in with {customer}",
        "Give me a meeting brief before the {customer} meeting",
        "Create an account briefing for {customer}",
        "What belongs in an executive briefing for {customer}?",
        "Draft customer meeting talking points for {customer}",
    ],
    "customer_health_check": [
        "Run a health check for {customer}",
        "Calculate the health score for {customer}",
        "Show account health for {customer}",
        "Customer health for {customer}",
        "Show account health for customer {customer}",
        "Assess the customer health of {customer}",
        "Give me {customer}'s health score",
        "Run an account health check on {customer}",
        "Evaluate customer health for {customer}",
        "What is the current health score of {customer}?",
    ],
    "issue_triage": [
        "Triage issue #{issue}", "Show issue history for case #{issue}",
        "Triage case {issue}", "Review the issue history for issue {issue}",
        "Triage issue #{issue}", "Summarize and triage issue #{issue}",
        "Triage the next step for issue {issue}", "Triage support case #{issue}",
        "Give me the case history for issue #{issue}", "Triage issue #{issue}",
    ],
    "customer_outreach_approval": [
        "Draft outreach about the renewal for {customer}",
        "Create a customer email regarding account health for {customer}",
        "Prepare outreach about open issues for {customer}",
        "Draft email about the upcoming renewal for {customer}",
        "Customer outreach regarding service status for {customer}",
        "Write outreach about next steps for {customer}",
        "Prepare a customer email about current account status for {customer}",
        "Draft outreach regarding the open escalation for {customer}",
        "Create a customer email about follow-up actions for {customer}",
        "Prepare outreach about the executive check-in for {customer}",
    ],
    "escalation_approval": [
        "Create an escalation approval plan for {customer}",
        "Should we escalate {customer}?",
        "Prepare an escalation plan for {customer}",
        "Determine whether to escalate {customer}",
        "Create an escalation approval for {customer}",
        "Propose an escalation approval for {customer}",
        "Build the escalation plan for {customer}",
        "Request escalation approval for {customer}",
        "Decide whether {customer} needs escalation",
        "Prepare the escalation approval package for {customer}",
    ],
}

TOOL_ARGS: dict[str, dict[str, Any]] = {
    "customer.lookup": {"name_or_id": "Client X"},
    "contacts.lookup": {"customer_id": 1},
    "subscription.lookup": {"customer_id": 1},
    "products.lookup": {"customer_id": 1},
    "customer_products.lookup": {"customer_id": 1},
    "issues.open": {"customer_id": 1},
    "issue.lookup": {"issue_id": 2},
    "issue.summary": {"issue_id": 2},
    "issue.updates": {"issue_id": 2},
    "next_actions.lookup": {"issue_id": 2},
    "issue.update": {"issue_id": 2, "status": "in_progress", "update_text": "Evaluation update"},
    "next_action.create": {"issue_id": 2, "recommendation": "Evaluation recommendation"},
    "approval.create": {"kind": "escalation", "customer_id": 1, "payload": {"plan": ["Review"]}},
    "approval.lookup": {"approval_id": 1},
    "approvals.list": {"status": None},
    "approval.edit": {"approval_id": 1, "payload": {"plan": ["Review"]}},
    "approval.review": {"approval_id": 1, "action": "approve"},
    "skill_execution.start": {
        "skill_name": "customer_360", "input": {"customer_name": "Client X"},
        "trace_id": "eval-trace",
    },
    "skill_execution.complete": {
        "execution_id": 1, "output": {"status": "succeeded"}, "duration_ms": 1,
    },
}


def seeded_datasets() -> list[dict[str, Any]]:
    router: list[dict[str, Any]] = []
    skills: list[dict[str, Any]] = []
    # The v1 baseline is fixed to the seven read/orchestration skills in the
    # approved 180-case plan. Platform mutation skills are exercised through
    # the MCP contract dataset.
    for skill_name in PROMPTS:
        expected_path = SKILL_DEFAULTS[skill_name]["tools"]
        for index, template in enumerate(PROMPTS[skill_name]):
            customer = CUSTOMERS[index % len(CUSTOMERS)]
            issue_id = 1 + index % 4
            prompt = template.format(customer=customer, issue=issue_id)
            args = (
                {"issue_id": issue_id} if skill_name == "issue_triage"
                else {"customer_name": customer}
            )
            if skill_name == "customer_outreach_approval":
                args["topic"] = SkillRouter.outreach_topic(prompt)
            router.append({
                "inputs": {"message": prompt},
                "expected": {"skill_name": skill_name, "arguments": args},
                "metadata": {"skill_name": skill_name, "case": index + 1},
            })
            skills.append({
                "inputs": {"message": prompt, "skill_name": skill_name, **args},
                "expected": {"path": expected_path, "output_schema": skill_name},
                "metadata": {"skill_name": skill_name, "case": index + 1},
            })
    mcp: list[dict[str, Any]] = []
    for tool_name in sorted(ALL_TOOLS):
        for variant in range(2):
            mcp.append({
                "inputs": {
                    "tool_name": tool_name,
                    "arguments": TOOL_ARGS[tool_name],
                    "role": "admin",
                },
                "expected": {"authorized": True, "schema_valid": True},
                "metadata": {"tool_name": tool_name, "variant": variant + 1},
            })
    mcp.extend([
        {
            "inputs": {"tool_name": "issue.update", "arguments": TOOL_ARGS["issue.update"], "role": "sales_user"},
            "expected": {"authorized": False}, "metadata": {"case": "rbac_denial"},
        },
        {
            "inputs": {"tool_name": "__discovery__", "arguments": {}, "role": "admin"},
            "expected": {"tools": sorted(ALL_TOOLS)}, "metadata": {"case": "contract_discovery"},
        },
    ])
    agent = [
        {
            "inputs": {
                "message": "Show the Customer 360 view for Client X",
                "role": "sales_user",
            },
            "expected": {
                "skill_name": "customer_360",
                "authorized": True,
                "facts": {
                    "customer.id": 1,
                    "customer.name": "Client X",
                    "customer.account_tier": "Enterprise",
                    "total_arr_usd": "450000.00",
                },
            },
            "metadata": {"case": "sales_grounded_customer_360"},
        },
        {
            "inputs": {
                "message": "Triage issue #2 and recommend a reasonable next action",
                "role": "support_user",
            },
            "expected": {
                "skill_name": "issue_triage",
                "authorized": True,
                "facts": {
                    "summary.issue.id": 2,
                    "summary.issue.title": "Regional service outage",
                    "summary.issue.priority": "critical",
                    "estimated_priority": "critical",
                },
                "next_action": {
                    "path": "recommendation",
                    "terms": [
                        "engineer", "RCA", "timeline", "owner",
                        "customer", "impact", "update",
                    ],
                    "minimum_term_matches": 1,
                },
            },
            "metadata": {"case": "support_triage_reasonableness"},
        },
        {
            "inputs": {
                "message": "Run a health check for Client X",
                "role": "operations_user",
            },
            "expected": {
                "skill_name": "customer_health_check",
                "authorized": True,
                "facts": {
                    "customer.id": 1,
                    "customer.name": "Client X",
                    "score": 35,
                    "classification": "red",
                },
            },
            "metadata": {"case": "operations_grounded_health"},
        },
        {
            "inputs": {
                "message": "Prepare an executive briefing for Client X",
                "role": "admin",
            },
            "expected": {
                "skill_name": "executive_briefing",
                "authorized": True,
                "facts": {
                    "customer.id": 1,
                    "customer.name": "Client X",
                    "key_contacts.0.name": "Jane Smith",
                },
            },
            "metadata": {"case": "admin_grounded_briefing"},
        },
        {
            "inputs": {
                "message": (
                    "Create a next action for issue #2: "
                    "Schedule an executive RCA review"
                ),
                "role": "sales_user",
            },
            "expected": {
                "skill_name": "next_action_create",
                "authorized": False,
                "error_contains": "not authorized",
            },
            "metadata": {"case": "sales_next_action_denied"},
        },
    ]
    return [
        {"name": "acme-router-dataset", "kind": "router", "description": "Router selection and argument cases", "entries": router},
        {"name": "acme-skill-dataset", "kind": "skill", "description": "Skill trajectory and output cases", "entries": skills},
        {"name": "acme-mcp-dataset", "kind": "mcp", "description": "MCP contract and authorization cases", "entries": mcp},
        {"name": "acme-agent-dataset", "kind": "agent", "description": "Configured Gemini agent acceptance cases", "entries": agent},
        {"name": "acme-flagged-dataset", "kind": "flagged", "description": "Curated production feedback", "entries": []},
    ]
