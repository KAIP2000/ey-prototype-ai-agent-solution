from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from app.agents.router import SkillRouter
from app.auth.context import AuthContext
from app.auth.dependencies import get_current_user
from app.db.in_memory import InMemoryAcmeStore
from app.dev.defaults import default_runtime_configuration
from app.evaluations.evaluator import DatasetEvaluationEngine
from app.evaluations.seeds import seeded_datasets
from app.main import create_app
from app.policies.tool_policies import ALL_TOOLS
from app.tools.gateway import AcmeToolGateway


def test_seed_inventory_has_required_baseline_and_agent_acceptance_coverage():
    datasets = {item["kind"]: item for item in seeded_datasets()}
    assert len(datasets["router"]["entries"]) == 70
    assert len(datasets["skill"]["entries"]) == 70
    assert len(datasets["mcp"]["entries"]) == 40
    assert len(datasets["agent"]["entries"]) == 5
    assert len(datasets["flagged"]["entries"]) == 0
    assert {
        entry["inputs"]["role"] for entry in datasets["agent"]["entries"]
    } == {"sales_user", "support_user", "operations_user", "admin"}

    router_counts: dict[str, int] = {}
    skill_counts: dict[str, int] = {}
    for entry in datasets["router"]["entries"]:
        name = entry["expected"]["skill_name"]
        router_counts[name] = router_counts.get(name, 0) + 1
    for entry in datasets["skill"]["entries"]:
        name = entry["inputs"]["skill_name"]
        skill_counts[name] = skill_counts.get(name, 0) + 1
    assert set(router_counts.values()) == {10}
    assert set(skill_counts.values()) == {10}
    covered_tools = {
        entry["inputs"]["tool_name"]
        for entry in datasets["mcp"]["entries"]
        if entry["inputs"]["tool_name"] != "__discovery__"
    }
    assert covered_tools == set(ALL_TOOLS)


def test_every_router_seed_matches_the_isolated_router():
    router = SkillRouter(default_runtime_configuration())
    dataset = next(
        item for item in seeded_datasets() if item["kind"] == "router"
    )
    mismatches = []
    for entry in dataset["entries"]:
        decision = router.route(**entry["inputs"])
        if (
            decision.skill_name != entry["expected"]["skill_name"]
            or decision.arguments != entry["expected"]["arguments"]
        ):
            mismatches.append({
                "prompt": entry["inputs"]["message"],
                "expected": entry["expected"],
                "actual": decision.model_dump(mode="json"),
            })
    assert mismatches == []


@pytest.mark.asyncio
async def test_write_tool_evaluation_fixture_is_disposable():
    store = InMemoryAcmeStore()
    original_issues = deepcopy(store.issues)
    disposable = deepcopy(store)
    gateway = AcmeToolGateway(disposable)
    admin = AuthContext(
        subject="eval", username="evaluation.admin", roles=frozenset({"admin"}),
    )
    await gateway.invoke(
        admin, "issue.update", issue_id=2, status="resolved",
        update_text="Evaluation-only update",
    )
    assert disposable.issues != original_issues
    assert store.issues == original_issues


@pytest.mark.asyncio
async def test_skill_evaluation_is_local_when_live_model_is_enabled():
    configuration = default_runtime_configuration().model_copy(deep=True)
    configuration.model.enabled = True
    dataset = next(
        item for item in seeded_datasets() if item["kind"] == "skill"
    )
    entry = {**dataset["entries"][0], "id": 1}

    result = await DatasetEvaluationEngine(None)._evaluate_entry(
        "skill", entry, configuration,
    )

    assert result["status"] == "passed"


class _FakeAgentModel:
    api_key = "acceptance-test-key"

    async def generate_json(self, _prompt, _schema):
        return {
            "skill_name": "issue_triage",
            "arguments": {"issue_id": 2},
            "selected_tools": [
                "issue.lookup", "issue.summary", "issue.updates",
                "next_actions.lookup",
            ],
            "reason": "The user requested issue triage and a next action.",
        }

    async def generate(self, _prompt):
        return "Grounded issue triage response."


@pytest.mark.asyncio
async def test_agent_acceptance_scores_model_selection_facts_and_next_action():
    configuration = default_runtime_configuration().model_copy(deep=True)
    configuration.model.enabled = True
    dataset = next(
        item for item in seeded_datasets() if item["kind"] == "agent"
    )
    entry = {**dataset["entries"][1], "id": 1}
    engine = DatasetEvaluationEngine(
        None, agent_model_factory=lambda _configuration: _FakeAgentModel(),
    )

    result = await engine._evaluate_entry("agent", entry, configuration)

    assert result["status"] == "passed"
    assert result["score"] == 1
    assert result["metrics"] == {
        "llm_skill_selection": True,
        "authorization_valid": True,
        "fact_grounding": True,
        "citations_present": True,
        "next_action_reasonable": True,
    }


def test_quality_routes_are_not_captured_by_numeric_runtime_evaluation_route():
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthContext(
        subject="admin", username="admin.demo", roles=frozenset({"admin"}),
    )
    with TestClient(app) as client:
        response = client.get("/api/dev/evaluations/datasets")
    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Evaluation Center requires the PostgreSQL runtime"
    )
