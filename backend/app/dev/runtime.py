import asyncio
import logging
import os
from typing import Any

from app.agents.gemini import GeminiProvider
from app.agents.runtime import AcmeAgent
from app.auth.context import AuthContext
from app.dev.defaults import with_platform_skills
from app.dev.repository import ControlPlaneRepository
from app.memory.session_memory import SessionMemory
from app.observability.langsmith import LangSmithTracer
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.dev_config import RuntimeConfiguration
from app.tools.gateway import ToolAuthorizationError
from app.tools.mcp_gateway import MCPToolGateway

logger = logging.getLogger(__name__)


class ConfiguredToolGateway:
    """Applies versioned enablement and skill allowlists before the RBAC gateway."""

    ALWAYS_ALLOWED = frozenset({"skill_execution.start", "skill_execution.complete"})

    def __init__(
        self, gateway: Any, configuration: RuntimeConfiguration,
        skill_name: str | None = None,
        selected_tools: frozenset[str] | None = None,
    ):
        self.gateway = gateway
        self.configuration = configuration
        self.skill_name = skill_name
        self.selected_tools = selected_tools

    async def invoke(self, user: AuthContext, tool_name: str, **arguments: Any) -> Any:
        tool = self.configuration.tools.get(tool_name)
        if tool_name not in self.ALWAYS_ALLOWED and (tool is None or not tool.enabled):
            raise ToolAuthorizationError(f"Tool is disabled by runtime configuration: {tool_name}")
        if self.skill_name and tool_name not in self.ALWAYS_ALLOWED:
            if (
                self.selected_tools is not None
                and tool_name not in self.selected_tools
            ):
                raise ToolAuthorizationError(
                    f"Tool {tool_name} was not selected by the agent plan",
                )
            skill = self.configuration.skills.get(self.skill_name)
            if skill is None or tool_name not in skill.allowed_tools:
                raise ToolAuthorizationError(
                    f"Skill {self.skill_name} is not configured to invoke {tool_name}",
                )
            if tool and tool.skills and self.skill_name not in tool.skills:
                raise ToolAuthorizationError(
                    f"Tool {tool_name} is not enabled for skill {self.skill_name}",
                )
        defaults = tool.defaults if tool else {}
        operation = self.gateway.invoke(
            user, tool_name, **{**defaults, **arguments},
        )
        return await asyncio.wait_for(
            operation, timeout=tool.timeout_seconds if tool else 30,
        )

    async def audit(self, user: AuthContext, action: str, resource: str) -> None:
        await self.gateway.audit(user, action, resource)

    def for_skill(
        self, skill_name: str, selected_tools: list[str] | None = None,
    ) -> "ConfiguredToolGateway":
        return ConfiguredToolGateway(
            self.gateway,
            self.configuration,
            skill_name,
            frozenset(selected_tools) if selected_tools is not None else None,
        )


def model_for(configuration: RuntimeConfiguration) -> GeminiProvider:
    model = configuration.model
    api_key = os.getenv(model.secret_ref, "") if model.enabled and model.secret_ref else ""
    return GeminiProvider(
        api_key=api_key, model=model.model, temperature=model.temperature,
        max_output_tokens=model.max_output_tokens,
    )


def production_gateway_for(configuration: RuntimeConfiguration) -> MCPToolGateway:
    server = next(
        server for server in configuration.mcp_servers.values() if server.enabled
    )
    token = os.getenv(server.secret_ref, "") if server.secret_ref else ""
    return MCPToolGateway(
        url=str(server.url), timeout_seconds=server.timeout_seconds,
        bearer_token=token or None,
    )


class RuntimeAgentResolver:
    """Reads the active pointer per request and builds a version-bound agent context."""

    def __init__(
        self, control_plane: ControlPlaneRepository, base_gateway: Any,
        memory: SessionMemory, production_mcp: bool = False,
        tracer: LangSmithTracer | None = None, evaluation_center: Any = None,
    ):
        self.control_plane = control_plane
        self.base_gateway = base_gateway
        self.memory = memory
        self.production_mcp = production_mcp
        self.tracer = tracer or LangSmithTracer()
        self.evaluation_center = evaluation_center
        self._configuration_cache: dict[int, RuntimeConfiguration] = {}

    async def chat(self, user: AuthContext, request: ChatRequest) -> ChatResponse:
        active = await self.control_plane.active()
        configuration = self._configuration_cache.setdefault(
            active.id, with_platform_skills(active.configuration),
        )
        base_gateway = (
            production_gateway_for(configuration)
            if self.production_mcp else self.base_gateway
        )
        gateway = ConfiguredToolGateway(base_gateway, configuration)
        agent = AcmeAgent(
            gateway, memory=self.memory, llm=model_for(configuration),
            tracer=self.tracer, runtime_config=configuration,
        )
        response = await agent.chat(user, request)
        if self.evaluation_center is not None:
            try:
                decision = agent.last_decision
                await self.evaluation_center.record_trace(
                    response.trace_id, user.username, request.session_id,
                    request.message, response.model_dump(mode="json"),
                    decision.model_dump(mode="json") if decision else {},
                )
            except Exception:
                logger.exception("Trace persistence failed; continuing chat response")
        return response
