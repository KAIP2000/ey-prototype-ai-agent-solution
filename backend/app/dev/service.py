import re

from app.dev.defaults import allowed_secret_refs
from app.dev.repository import ControlPlaneError
from app.policies.tool_policies import ALL_TOOLS
from app.schemas.dev_config import RuntimeConfiguration


def validate_runtime_configuration(configuration: RuntimeConfiguration) -> None:
    known_skills = set(configuration.skills)
    known_tools = set(ALL_TOOLS)
    secret_refs = allowed_secret_refs()
    unknown_tools = set(configuration.tools) - known_tools
    if unknown_tools:
        raise ControlPlaneError(
            f"Unknown tools cannot be configured: {', '.join(sorted(unknown_tools))}",
        )
    protected_tools = {"skill_execution.start", "skill_execution.complete"}
    disabled_protected = [
        name for name in protected_tools
        if name not in configuration.tools or not configuration.tools[name].enabled
    ]
    if disabled_protected:
        raise ControlPlaneError("Skill execution ledger tools cannot be disabled")
    if configuration.model.secret_ref and configuration.model.secret_ref not in secret_refs:
        raise ControlPlaneError("Model secret_ref is not allowlisted")
    for name, server in configuration.mcp_servers.items():
        if server.secret_ref and server.secret_ref not in secret_refs:
            raise ControlPlaneError(f"MCP server {name} secret_ref is not allowlisted")
    if not any(server.enabled for server in configuration.mcp_servers.values()):
        raise ControlPlaneError("At least one MCP server must be enabled")
    for name, skill in configuration.skills.items():
        for pattern in skill.trigger_patterns:
            try:
                re.compile(pattern, re.IGNORECASE)
            except re.error as exc:
                raise ControlPlaneError(
                    f"Skill {name} contains an invalid trigger pattern: {exc}",
                ) from exc
        unknown_allowed = set(skill.allowed_tools) - known_tools
        if unknown_allowed:
            raise ControlPlaneError(
                f"Skill {name} references unknown tools: "
                f"{', '.join(sorted(unknown_allowed))}",
            )
        disabled = [
            tool for tool in skill.allowed_tools
            if tool in configuration.tools and not configuration.tools[tool].enabled
        ]
        if skill.enabled and disabled:
            raise ControlPlaneError(
                f"Enabled skill {name} references disabled tools: {', '.join(disabled)}",
            )
    for name, tool in configuration.tools.items():
        unknown_skills = set(tool.skills) - known_skills
        if unknown_skills:
            raise ControlPlaneError(
                f"Tool {name} references unknown skills: "
                f"{', '.join(sorted(unknown_skills))}",
            )
