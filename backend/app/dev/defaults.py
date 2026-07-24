import os

from app.config import settings
from app.policies.tool_policies import ALL_TOOLS
from app.schemas.dev_config import (
    MCPServerConfiguration,
    ModelConfiguration,
    PromptConfiguration,
    RuntimeConfiguration,
    SkillConfiguration,
    ToolConfiguration,
)


SKILL_DEFAULTS: dict[str, dict] = {
    "issue_update": {
        "description": "Update an issue status and append an operator note.",
        "patterns": [
            r"\b(?:update|change|set|mark|resolve|close|reopen)\b.{0,80}\b(?:issue|case)\b",
        ],
        "tools": ["issue.update"],
    },
    "next_action_create": {
        "description": "Create a recommended next action for an issue.",
        "patterns": [
            r"\b(?:create|add|record)\b.{0,80}\bnext action\b",
            r"\bnext action\b.{0,80}\b(?:create|add|record)\b",
        ],
        "tools": ["next_action.create"],
    },
    "customer_outreach_approval": {
        "description": "Prepare grounded customer outreach for human approval.",
        "patterns": [r"\b(outreach|draft email|customer email)\b"],
        "tools": [
            "customer.lookup", "contacts.lookup", "issues.open", "subscription.lookup",
            "customer_products.lookup", "approval.create",
        ],
    },
    "escalation_approval": {
        "description": "Prepare a grounded escalation plan for human approval.",
        "patterns": [
            r"escalat.*\b(approval|approve|plan)\b",
            r"\b(determine|decide)\s+whether\b",
            r"\bshould\b.+\bescalat",
        ],
        "tools": [
            "customer.lookup", "issues.open", "subscription.lookup", "issue.summary",
            "approval.create",
        ],
    },
    "issue_triage": {
        "description": "Summarize an issue and recommend its next action.",
        "patterns": [r"\b(triage|issue history|case history)\b"],
        "tools": [
            "issue.lookup", "issue.summary", "issue.updates", "next_actions.lookup",
        ],
    },
    "customer_360": {
        "description": "Return a complete grounded customer account view.",
        "patterns": [r"\b(customer 360|360 view|full profile|customer profile)\b"],
        "tools": [
            "customer.lookup", "contacts.lookup", "products.lookup",
            "subscription.lookup", "issues.open",
        ],
    },
    "executive_briefing": {
        "description": "Prepare executive talking points from customer records.",
        "patterns": [
            r"\b(executive brief|meeting brief|briefing|talking points|check-in)\b",
        ],
        "tools": [
            "customer.lookup", "issues.open", "contacts.lookup", "subscription.lookup",
            "issue.summary",
        ],
    },
    "customer_health_check": {
        "description": "Calculate the deterministic customer health score.",
        "patterns": [r"\b(health score|health check|account health|customer health)\b"],
        "tools": [
            "customer.lookup", "issues.open", "subscription.lookup",
            "customer_products.lookup", "contacts.lookup",
        ],
    },
    "customer_escalation_summary": {
        "description": "Summarize current escalation risk and missing information.",
        "patterns": [r"escalat"],
        "tools": [
            "customer.lookup", "issues.open", "subscription.lookup",
            "customer_products.lookup", "contacts.lookup", "issue.summary",
        ],
    },
}

PLATFORM_SKILLS = frozenset({"issue_update", "next_action_create"})


def default_runtime_configuration() -> RuntimeConfiguration:
    secret_ref = (
        "GEMINI_API_KEY"
        if settings.gemini_api_key and "GEMINI_API_KEY" in allowed_secret_refs()
        else None
    )
    model_enabled = bool(secret_ref and settings.gemini_model)
    mcp_url = settings.mcp_url
    if not mcp_url.startswith(("http://", "https://")):
        mcp_url = "http://mcp-server:8001/mcp"
    skills = {
        name: SkillConfiguration(
            description=value["description"],
            trigger_patterns=value["patterns"],
            prompt_template=(
                "Using only the grounded JSON below, write a concise operational response. "
                "Do not invent facts.\n\n{result}"
            ),
            allowed_tools=value["tools"],
        )
        for name, value in SKILL_DEFAULTS.items()
    }
    tools = {
        name: ToolConfiguration(
            skills=[skill for skill, value in skills.items() if name in value.allowed_tools],
        )
        for name in sorted(ALL_TOOLS)
    }
    return RuntimeConfiguration(
        prompts=PromptConfiguration(
            global_system=(
                "You are OneView, ACME Operations' grounded operational assistant. "
                "Use only supplied business data."
            ),
            skill_templates={
                name: value.prompt_template for name, value in skills.items()
            },
        ),
        model=ModelConfiguration(
            enabled=model_enabled,
            model=settings.gemini_model,
            secret_ref=secret_ref,
        ),
        skills=skills,
        mcp_servers={
            "acme": MCPServerConfiguration(enabled=True, url=mcp_url),
        },
        tools=tools,
    )


def with_platform_skills(
    configuration: RuntimeConfiguration,
) -> RuntimeConfiguration:
    """Add skills introduced by application upgrades to older stored configurations."""
    defaults = default_runtime_configuration()
    missing = PLATFORM_SKILLS.difference(configuration.skills)
    tool_links_missing = any(
        skill_name not in configuration.tools[tool_name].skills
        for skill_name, tool_name in (
            ("issue_update", "issue.update"),
            ("next_action_create", "next_action.create"),
        )
        if tool_name in configuration.tools
    )
    if not missing and not tool_links_missing:
        return configuration

    upgraded = configuration.model_copy(deep=True)
    for skill_name in missing:
        upgraded.skills[skill_name] = defaults.skills[skill_name]
        upgraded.prompts.skill_templates[skill_name] = (
            defaults.prompts.skill_templates[skill_name]
        )
    for skill_name, tool_name in (
        ("issue_update", "issue.update"),
        ("next_action_create", "next_action.create"),
    ):
        if tool_name not in upgraded.tools:
            upgraded.tools[tool_name] = defaults.tools[tool_name]
        elif skill_name not in upgraded.tools[tool_name].skills:
            upgraded.tools[tool_name].skills.append(skill_name)
    return upgraded


def allowed_secret_refs() -> set[str]:
    configured = os.getenv("DEV_SECRET_REFS", "GEMINI_API_KEY,MCP_AUTH_TOKEN")
    return {item.strip() for item in configured.split(",") if item.strip()}
