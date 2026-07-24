import asyncio
import os
import statistics
from time import perf_counter
from typing import Any, Protocol

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.agents.runtime import AcmeAgent
from app.auth.context import AuthContext
from app.db.in_memory import InMemoryAcmeStore
from app.dev.repository import ControlPlaneRepository
from app.dev.runtime import ConfiguredToolGateway, model_for
from app.memory.session_memory import SessionMemory
from app.policies.tool_policies import can_invoke_tool
from app.schemas.chat import ChatRequest
from app.schemas.dev_config import RuntimeConfiguration
from app.tools.gateway import AcmeToolGateway

ADMIN = AuthContext(
    subject="evaluation-admin", username="evaluation.admin",
    roles=frozenset({"admin"}),
)
SALES = AuthContext(
    subject="evaluation-sales", username="evaluation.sales",
    roles=frozenset({"sales_user"}),
)

SCENARIOS = [
    ("customer_escalation_summary", "Create an escalation summary for Client X"),
    ("customer_360", "Show the Customer 360 view for Client X"),
    ("executive_briefing", "Prepare an executive briefing for Client X"),
    ("customer_health_check", "Run a health check for Client X"),
    ("issue_triage", "Triage issue #2"),
    ("customer_outreach_approval", "Draft outreach about the renewal for Client X"),
    ("escalation_approval", "Create an escalation approval plan for Client X"),
]


class _DeterministicModel:
    api_key = None


class Evaluator(Protocol):
    async def evaluate(
        self, baseline: RuntimeConfiguration, candidate: RuntimeConfiguration,
    ) -> tuple[str, dict[str, Any]]: ...


class BuiltInRegressionEvaluator:
    def __init__(self, check_mcp_contract: bool = True):
        self.check_mcp_contract = check_mcp_contract

    @staticmethod
    async def _scenario(
        configuration: RuntimeConfiguration, expected_skill: str, prompt: str,
        run_number: int,
    ) -> tuple[bool, float, str]:
        store = InMemoryAcmeStore()
        gateway = ConfiguredToolGateway(AcmeToolGateway(store), configuration)
        agent = AcmeAgent(
            gateway,
            memory=SessionMemory(),
            llm=(
                model_for(configuration)
                if configuration.model.enabled else _DeterministicModel()
            ),
            runtime_config=configuration,
        )
        started = perf_counter()
        try:
            response = await agent.chat(
                ADMIN,
                ChatRequest(
                    session_id=f"eval-{expected_skill}-{run_number}", message=prompt,
                ),
            )
            elapsed = (perf_counter() - started) * 1000
            grounded = (
                "customer:1" in response.citations
                or expected_skill == "issue_triage" and "issue:2" in response.citations
            )
            valid = (
                response.skill_name == expected_skill
                and response.structured_result is not None
                and grounded
                and bool(response.tool_calls)
            )
            return valid, elapsed, "" if valid else "Routing, schema, or grounding check failed"
        except Exception as exc:
            return False, (perf_counter() - started) * 1000, str(exc)

    async def _run_suite(
        self, configuration: RuntimeConfiguration,
    ) -> tuple[list[dict[str, Any]], list[float]]:
        checks: list[dict[str, Any]] = []
        timings: list[float] = []
        for expected, prompt in SCENARIOS:
            await self._scenario(configuration, expected, prompt, -1)
            scenario_times: list[float] = []
            passed = True
            detail = ""
            for run_number in range(3):
                valid, elapsed, reason = await self._scenario(
                    configuration, expected, prompt, run_number,
                )
                scenario_times.append(elapsed)
                passed = passed and valid
                detail = detail or reason
            median_ms = statistics.median(scenario_times)
            timings.append(median_ms)
            checks.append({
                "name": expected, "passed": passed, "median_ms": round(median_ms, 3),
                "detail": detail,
            })
        policy_passed = (
            not can_invoke_tool(SALES, "issue.update")
            and not can_invoke_tool(SALES, "next_action.create")
            and can_invoke_tool(ADMIN, "customer.lookup")
        )
        checks.append({
            "name": "rbac_tool_policy", "passed": policy_passed,
            "detail": "" if policy_passed else "Restricted tool policy changed",
        })
        return checks, timings

    async def _mcp_contract(
        self, configuration: RuntimeConfiguration,
    ) -> dict[str, Any]:
        if not self.check_mcp_contract:
            return {"name": "mcp_contract", "passed": True, "detail": "Skipped in local fixture mode"}
        required = {
            name for name, tool in configuration.tools.items() if tool.enabled
        }
        errors: list[str] = []
        available: set[str] = set()
        for name, server in configuration.mcp_servers.items():
            if not server.enabled:
                continue
            headers = None
            if server.secret_ref:
                token = os.getenv(server.secret_ref, "")
                if not token:
                    errors.append(f"{name}: configured secret is unavailable")
                    continue
                headers = {"Authorization": f"Bearer {token}"}
            try:
                async with httpx.AsyncClient(
                    headers=headers, timeout=server.timeout_seconds,
                ) as http_client:
                    async with streamable_http_client(
                        str(server.url), http_client=http_client,
                    ) as (read_stream, write_stream, _):
                        async with ClientSession(read_stream, write_stream) as session:
                            await session.initialize()
                            tools = await session.list_tools()
                            available.update(item.name for item in tools.tools)
            except Exception as exc:
                errors.append(f"{name}: {type(exc).__name__}")
        missing = sorted(required - available)
        if missing:
            errors.append(f"missing tools: {', '.join(missing)}")
        return {
            "name": "mcp_contract", "passed": not errors,
            "detail": "; ".join(errors),
        }

    @staticmethod
    async def _model_contract(configuration: RuntimeConfiguration) -> dict[str, Any]:
        model = configuration.model
        if not model.enabled:
            return {
                "name": "model_provider", "passed": True,
                "detail": "Generative responses are disabled",
            }
        if not model.secret_ref or not os.getenv(model.secret_ref):
            return {
                "name": "model_provider", "passed": False,
                "detail": "Enabled model secret reference is unavailable",
            }
        try:
            response = await model_for(configuration).generate(
                "Provider health check. Reply with exactly OK.",
            )
            passed = bool(response.strip())
            detail = "" if passed else "Model provider returned an empty response"
        except Exception as exc:
            passed = False
            detail = f"Model provider check failed: {type(exc).__name__}"
        return {
            "name": "model_provider", "passed": passed,
            "detail": detail,
        }

    async def evaluate(
        self, baseline: RuntimeConfiguration, candidate: RuntimeConfiguration,
    ) -> tuple[str, dict[str, Any]]:
        baseline_checks, baseline_timings = await self._run_suite(baseline)
        candidate_checks, candidate_timings = await self._run_suite(candidate)
        candidate_checks.extend([
            await self._model_contract(candidate),
            await self._mcp_contract(candidate),
        ])
        baseline_quality = sum(item["passed"] for item in baseline_checks)
        candidate_quality = sum(item["passed"] for item in candidate_checks[:-2])
        baseline_median = statistics.median(baseline_timings)
        candidate_median = statistics.median(candidate_timings)
        latency_delta = (
            ((candidate_median - baseline_median) / baseline_median) * 100
            if baseline_median else 0
        )
        quality_passed = (
            all(item["passed"] for item in candidate_checks)
            and candidate_quality >= baseline_quality
        )
        latency_passed = candidate_median <= baseline_median * 1.10
        passed = quality_passed and latency_passed
        results = {
            "passed": passed,
            "quality_passed": quality_passed,
            "latency_passed": latency_passed,
            "baseline_passed_checks": baseline_quality,
            "candidate_passed_checks": candidate_quality,
            "baseline_median_ms": round(baseline_median, 3),
            "candidate_median_ms": round(candidate_median, 3),
            "latency_delta_percent": round(latency_delta, 2),
            "threshold_percent": 10,
            "checks": candidate_checks,
        }
        return ("passed" if passed else "failed"), results


class EvaluationRunner:
    def __init__(
        self, repository: ControlPlaneRepository, evaluator: Evaluator,
    ):
        self.repository = repository
        self.evaluator = evaluator

    async def process_next(self) -> bool:
        run = await self.repository.claim_evaluation()
        if run is None:
            return False
        try:
            baseline = (await self.repository.candidate(run.baseline_version_id)).candidate
            candidate = (await self.repository.candidate(run.candidate_version_id)).candidate
            status, results = await self.evaluator.evaluate(
                baseline.configuration, candidate.configuration,
            )
        except Exception as exc:
            status = "error"
            results = {
                "passed": False, "error": type(exc).__name__,
                "detail": str(exc) or "Evaluation failed",
            }
        await self.repository.complete_evaluation(run.id, status, results)
        return True

    async def run_forever(self, poll_seconds: float = 2) -> None:
        while True:
            processed = await self.process_next()
            if not processed:
                await asyncio.sleep(poll_seconds)
