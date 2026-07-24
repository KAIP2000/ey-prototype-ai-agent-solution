import statistics
from collections import Counter
from time import perf_counter
from typing import Any

from app.agents.router import SkillRouter
from app.agents.runtime import AcmeAgent
from app.auth.context import AuthContext
from app.db.in_memory import InMemoryAcmeStore
from app.dev.runtime import ConfiguredToolGateway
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
}


class _NoModel:
    api_key = None


class _NoTrace:
    def record(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _ordered_subsequence(expected: list[str], actual: list[str]) -> bool:
    iterator = iter(actual)
    return all(any(item == candidate for candidate in iterator) for item in expected)


class DatasetEvaluationEngine:
    def __init__(self, repository: EvaluationCenterRepository):
        self.repository = repository

    async def execute(
        self, run_id: int, configuration: RuntimeConfiguration,
        create_baseline: bool = False,
    ) -> dict[str, Any]:
        run = await self.repository.claim_run(run_id)
        if not run:
            return await self.repository.run(run_id)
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
            redundancy_valid = max(counts.values(), default=0) <= 10
            output_valid = response.structured_result is not None
            grounded = bool(response.citations)
            passed = (
                response.skill_name == entry["inputs"]["skill_name"]
                and path_valid and redundancy_valid and output_valid and grounded
            )
            actual = {
                "skill_name": response.skill_name, "path": actual_path,
                "output": response.structured_result,
                "citations": response.citations,
            }
            metrics = {
                "path_sequence_match": path_valid,
                "redundancy_valid": redundancy_valid,
                "output_schema_valid": output_valid,
                "grounded": grounded,
                "trajectory_efficiency": None,
                "correctness_judge": None,
            }
        else:
            actual, metrics, passed = await self._evaluate_mcp(entry)
        duration_ms = round((perf_counter() - started) * 1000, 3)
        return {
            "dataset_entry_id": entry["id"], "layer": layer,
            "status": "passed" if passed else "failed",
            "score": 1.0 if passed else 0.0, "duration_ms": duration_ms,
            "expected": expected, "actual": actual, "metrics": metrics,
            "error": None if passed else f"{layer} expectation mismatch",
        }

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
        for layer in ("router", "skill", "mcp"):
            rows = [item for item in results if item["layer"] == layer]
            summary[f"{layer}_accuracy"] = round(
                sum(item["status"] == "passed" for item in rows) / len(rows) * 100, 2,
            ) if rows else 0
        return summary
