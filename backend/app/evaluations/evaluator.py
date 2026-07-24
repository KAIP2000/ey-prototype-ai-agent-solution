import statistics
from collections import Counter
from time import perf_counter
from typing import Any

from app.agents.router import SkillRouter
from app.agents.runtime import AcmeAgent
from app.auth.context import AuthContext
from app.db.in_memory import InMemoryAcmeStore
from app.dev.defaults import with_platform_skills
from app.dev.runtime import ConfiguredToolGateway, model_for
from app.evaluations.repository import EvaluationCenterRepository
from app.memory.session_memory import SessionMemory
from app.policies.tool_policies import ALL_TOOLS
from app.schemas.chat import ChatRequest
from app.schemas.dev_config import RuntimeConfiguration
from app.tools.gateway import AcmeToolGateway, ToolAuthorizationError

ADMIN = AuthContext(
    subject="evaluation-admin", username="evaluation.admin",
    roles=frozenset({"admin"}),
)
ROLE_USERS = {
    "admin": ADMIN,
    "sales_user": AuthContext(
        subject="evaluation-sales", username="evaluation.sales",
        roles=frozenset({"sales_user"}),
    ),
    "support_user": AuthContext(
        subject="evaluation-support", username="evaluation.support",
        roles=frozenset({"support_user"}),
    ),
    "operations_user": AuthContext(
        subject="evaluation-operations", username="evaluation.operations",
        roles=frozenset({"operations_user"}),
    ),
}


class _NoModel:
    api_key = None


class _NoTrace:
    def record(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _ordered_subsequence(expected: list[str], actual: list[str]) -> bool:
    iterator = iter(actual)
    return all(any(item == candidate for candidate in iterator) for item in expected)


def _value_at_path(value: Any, path: str) -> Any:
    current = value
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list) and part.isdigit():
            index = int(part)
            current = current[index] if index < len(current) else None
        else:
            return None
    return current


def _fact_equal(actual: Any, expected: Any) -> bool:
    return actual == expected or str(actual) == str(expected)


class DatasetEvaluationEngine:
    def __init__(
        self, repository: EvaluationCenterRepository,
        agent_model_factory: Any = model_for,
    ):
        self.repository = repository
        self.agent_model_factory = agent_model_factory

    async def execute(
        self, run_id: int, configuration: RuntimeConfiguration,
        create_baseline: bool = False,
    ) -> dict[str, Any]:
        run = await self.repository.claim_run(run_id)
        if not run:
            return await self.repository.run(run_id)
        configuration = with_platform_skills(configuration)
        results: list[dict[str, Any]] = []
        try:
            datasets = {
                dataset["kind"]: dataset
                for dataset in await self.repository.datasets()
            }
            for layer in run["layers"]:
                dataset = await self.repository.dataset(datasets[layer]["id"])
                for entry in dataset["entries"]:
                    results.append(
                        await self._evaluate_entry(layer, entry, configuration),
                    )
            summary = self._summary(results)
            status = "passed" if all(
                item["status"] == "passed" for item in results
            ) else "failed"
        except Exception as exc:
            summary = {
                "total_cases": len(results), "error": type(exc).__name__,
                "detail": str(exc),
            }
            status = "error"
        return await self.repository.complete_run(
            run_id, status, summary, results,
            create_baseline=create_baseline,
        )

    async def _evaluate_entry(
        self, layer: str, entry: dict[str, Any],
        configuration: RuntimeConfiguration,
    ) -> dict[str, Any]:
        started = perf_counter()
        expected = entry["expected"]
        score = 0.0
        if layer == "router":
            decision = SkillRouter(configuration).route(**entry["inputs"])
            actual = decision.model_dump(mode="json")
            passed = (
                actual["skill_name"] == expected["skill_name"]
                and actual["arguments"] == expected["arguments"]
            )
            metrics = {
                "tool_selection_accuracy": float(
                    actual["skill_name"] == expected["skill_name"],
                ),
                "argument_schema_valid": actual["arguments"] == expected["arguments"],
                "intent_relevance": None,
            }
        elif layer == "skill":
            # Skill-path evaluation is deterministic and must remain available
            # without model credentials. Model/judge quality is advisory and is
            # evaluated separately, so disable model-based routing/generation for
            # this disposable replay even when the live runtime enables Gemini.
            replay_configuration = configuration.model_copy(
                update={
                    "model": configuration.model.model_copy(
                        update={"enabled": False},
                    ),
                },
                deep=True,
            )
            store = InMemoryAcmeStore()
            gateway = ConfiguredToolGateway(
                AcmeToolGateway(store), replay_configuration,
            )
            agent = AcmeAgent(
                gateway, memory=SessionMemory(), llm=_NoModel(),
                tracer=_NoTrace(), runtime_config=replay_configuration,
            )
            response = await agent.chat(
                ADMIN, ChatRequest(
                    session_id=f"skill-eval-{entry['id']}",
                    message=entry["inputs"]["message"],
                ),
            )
            actual_path = response.tool_calls
            counts = Counter(actual_path)
            path_valid = _ordered_subsequence(expected["path"], actual_path)
            plan_valid = (
                set(expected["path"]).issubset(response.planned_tools)
                and set(actual_path).issubset(response.planned_tools)
            )
            redundancy_valid = max(counts.values(), default=0) <= 10
            output_valid = response.structured_result is not None
            grounded = bool(response.citations)
            passed = (
                response.skill_name == entry["inputs"]["skill_name"]
                and path_valid and plan_valid and redundancy_valid
                and output_valid and grounded
            )
            actual = {
                "skill_name": response.skill_name, "path": actual_path,
                "planned_tools": response.planned_tools,
                "output": response.structured_result,
                "citations": response.citations,
            }
            metrics = {
                "path_sequence_match": path_valid,
                "tool_plan_honored": plan_valid,
                "redundancy_valid": redundancy_valid,
                "output_schema_valid": output_valid,
                "grounded": grounded,
                "trajectory_efficiency": None,
                "correctness_judge": None,
            }
        elif layer == "mcp":
            actual, metrics, passed = await self._evaluate_mcp(entry)
        else:
            actual, metrics, passed, score = await self._evaluate_agent(
                entry, configuration,
            )
        duration_ms = round((perf_counter() - started) * 1000, 3)
        return {
            "dataset_entry_id": entry["id"], "layer": layer,
            "status": "passed" if passed else "failed",
            "score": score if layer == "agent" else (1.0 if passed else 0.0),
            "duration_ms": duration_ms,
            "expected": expected, "actual": actual, "metrics": metrics,
            "error": None if passed else f"{layer} expectation mismatch",
        }

    async def _evaluate_agent(
        self, entry: dict[str, Any], configuration: RuntimeConfiguration,
    ) -> tuple[dict[str, Any], dict[str, Any], bool, float]:
        inputs = entry["inputs"]
        expected = entry["expected"]
        store = InMemoryAcmeStore()
        gateway = ConfiguredToolGateway(AcmeToolGateway(store), configuration)
        agent = AcmeAgent(
            gateway, memory=SessionMemory(),
            llm=self.agent_model_factory(configuration),
            tracer=_NoTrace(), runtime_config=configuration,
        )
        user = ROLE_USERS[inputs["role"]]
        response = None
        authorization_error = None
        try:
            response = await agent.chat(
                user,
                ChatRequest(
                    session_id=f"agent-acceptance-{entry['id']}",
                    message=inputs["message"],
                ),
            )
            authorized = True
        except ToolAuthorizationError as exc:
            authorized = False
            authorization_error = str(exc)

        decision = agent.last_decision
        selection_valid = bool(
            decision and decision.skill_name == expected["skill_name"]
        )
        authorization_valid = authorized == expected["authorized"]
        if response is None:
            error_valid = (
                not expected["authorized"]
                and expected.get("error_contains", "").lower()
                in (authorization_error or "").lower()
            )
            checks = [selection_valid, authorization_valid, error_valid]
            metrics = {
                "llm_skill_selection": selection_valid,
                "authorization_valid": authorization_valid,
                "expected_error_valid": error_valid,
                "fact_grounding": None,
                "next_action_reasonable": None,
            }
            actual = {
                "skill_name": decision.skill_name if decision else None,
                "arguments": decision.arguments if decision else {},
                "selected_tools": decision.selected_tools if decision else [],
                "authorized": authorized,
                "error": authorization_error,
            }
            return actual, metrics, all(checks), sum(checks) / len(checks)

        output = response.structured_result or {}
        fact_results = {
            path: {
                "expected": expected_value,
                "actual": _value_at_path(output, path),
                "passed": _fact_equal(
                    _value_at_path(output, path), expected_value,
                ),
            }
            for path, expected_value in expected.get("facts", {}).items()
        }
        facts_valid = all(
            result["passed"] for result in fact_results.values()
        )
        citations_valid = bool(response.citations)
        next_action = expected.get("next_action")
        next_action_reasonable = True
        recommendation = None
        if next_action:
            recommendation = str(
                _value_at_path(output, next_action["path"]) or "",
            )
            matches = sum(
                term.lower() in recommendation.lower()
                for term in next_action["terms"]
            )
            next_action_reasonable = (
                len(recommendation.strip()) >= 20
                and matches >= next_action["minimum_term_matches"]
            )
        checks = [
            selection_valid, authorization_valid, facts_valid, citations_valid,
        ]
        if next_action:
            checks.append(next_action_reasonable)
        metrics = {
            "llm_skill_selection": selection_valid,
            "authorization_valid": authorization_valid,
            "fact_grounding": facts_valid,
            "citations_present": citations_valid,
            "next_action_reasonable": (
                next_action_reasonable if next_action else None
            ),
        }
        actual = {
            "skill_name": response.skill_name,
            "arguments": decision.arguments if decision else {},
            "selected_tools": decision.selected_tools if decision else [],
            "authorized": authorized,
            "facts": fact_results,
            "recommendation": recommendation,
            "citations": response.citations,
            "output": output,
        }
        return actual, metrics, all(checks), sum(checks) / len(checks)

    @staticmethod
    async def _evaluate_mcp(
        entry: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any], bool]:
        inputs = entry["inputs"]
        expected = entry["expected"]
        tool_name = inputs["tool_name"]
        if tool_name == "__discovery__":
            actual = {"tools": sorted(ALL_TOOLS)}
            passed = actual == expected
            return actual, {
                "discovery_valid": passed, "schema_valid": passed,
            }, passed
        store = InMemoryAcmeStore()
        gateway = AcmeToolGateway(store)
        user = ROLE_USERS[inputs["role"]]
        # Build disposable prerequisites for approval and execution lifecycle tools.
        if tool_name in {"approval.lookup", "approval.edit", "approval.review"}:
            store.create_approval(
                "escalation", 1, {"plan": ["Review"]}, user.username,
            )
        if tool_name == "skill_execution.complete":
            store.start_skill_execution(
                "customer_360", user.username, {}, "eval-trace",
            )
        try:
            result = await gateway.invoke(
                user, tool_name, **inputs["arguments"],
            )
            actual = {
                "authorized": True,
                "schema_valid": result is not None,
                "result_type": type(result).__name__,
            }
        except ToolAuthorizationError:
            actual = {"authorized": False, "schema_valid": True}
        passed = (
            actual["authorized"] == expected["authorized"]
            and actual.get("schema_valid", False)
        )
        return actual, {
            "authorization_valid": actual["authorized"] == expected["authorized"],
            "schema_valid": actual.get("schema_valid", False),
        }, passed

    @staticmethod
    def _summary(results: list[dict[str, Any]]) -> dict[str, Any]:
        summary: dict[str, Any] = {
            "total_cases": len(results),
            "passed_cases": sum(item["status"] == "passed" for item in results),
            "failed_cases": sum(item["status"] != "passed" for item in results),
            "average_duration_ms": round(statistics.mean(
                [item["duration_ms"] for item in results],
            ), 3) if results else 0,
            "warnings": [],
        }
        for layer in ("router", "skill", "mcp", "agent"):
            rows = [item for item in results if item["layer"] == layer]
            summary[f"{layer}_accuracy"] = round(
                (
                    sum(item["score"] for item in rows)
                    if layer == "agent"
                    else sum(item["status"] == "passed" for item in rows)
                ) / len(rows) * 100,
                2,
            ) if rows else 0
        return summary
