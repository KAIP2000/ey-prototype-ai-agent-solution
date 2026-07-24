from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, Awaitable, Callable

from pydantic import BaseModel

from app.auth.context import AuthContext
from app.observability.langsmith import LangSmithTracer
from app.observability.tracing import trace_id
from app.schemas.skill import SkillRunResult

SENSITIVE_KEYS = {"authorization", "password", "token", "api_key", "secret"}


def sanitize(value: Any) -> Any:
    """Convert values to JSON-safe data and redact common credential fields."""
    if isinstance(value, BaseModel):
        return sanitize(value.model_dump(mode="json"))
    if isinstance(value, dict):
        return {
            str(key): "[REDACTED]"
            if any(marker in str(key).lower() for marker in SENSITIVE_KEYS)
            else sanitize(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        return [sanitize(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


@dataclass
class SkillOutcome:
    result: BaseModel
    citations: list[str] = field(default_factory=list)
    tool_calls: list[str] = field(default_factory=list)


async def optionally_polish(llm: Any, prompt: str, fallback: str) -> str:
    """Polish narrative only; provider failures never remove deterministic output."""
    if llm is None or not getattr(llm, "api_key", None):
        return fallback
    try:
        polished = await llm.generate(prompt)
        return polished.strip() or fallback
    except Exception:
        return fallback


class SkillExecutionService:
    def __init__(
        self, gateway: Any, tracer: LangSmithTracer | None = None,
        clock: Callable[[], float] = perf_counter,
    ):
        self.gateway = gateway
        self.tracer = tracer or LangSmithTracer()
        self.clock = clock

    async def run(
        self, user: AuthContext, skill_name: str, input_data: dict[str, Any],
        operation: Callable[[], Awaitable[SkillOutcome]],
    ) -> SkillRunResult:
        trace = trace_id()
        started = self.clock()
        safe_input = sanitize(input_data)
        execution = await self.gateway.invoke(
            user, "skill_execution.start", skill_name=skill_name, input=safe_input, trace_id=trace,
        )
        try:
            outcome = await operation()
            safe_result = sanitize(outcome.result)
            duration_ms = max(0, round((self.clock() - started) * 1000))
            ledger_output = {"status": "succeeded", "result": safe_result}
            await self.gateway.invoke(
                user, "skill_execution.complete", execution_id=execution.id,
                output=ledger_output, duration_ms=duration_ms,
            )
            self.tracer.record(
                trace, skill_name, safe_input,
                {**ledger_output, "execution_id": execution.id, "duration_ms": duration_ms},
            )
            return SkillRunResult(
                skill_name=skill_name, result=safe_result, execution_id=execution.id,
                trace_id=trace, duration_ms=duration_ms, citations=outcome.citations,
                tool_calls=outcome.tool_calls,
            )
        except Exception as exc:
            duration_ms = max(0, round((self.clock() - started) * 1000))
            ledger_output = {
                "status": "failed",
                "error": {"type": type(exc).__name__, "message": "Skill execution failed"},
            }
            try:
                await self.gateway.invoke(
                    user, "skill_execution.complete", execution_id=execution.id,
                    output=sanitize(ledger_output), duration_ms=duration_ms,
                )
            finally:
                self.tracer.record(
                    trace, skill_name, safe_input,
                    {**ledger_output, "execution_id": execution.id, "duration_ms": duration_ms},
                )
            raise
