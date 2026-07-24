from datetime import date

import pytest

from app.auth.context import AuthContext
from app.db.in_memory import InMemoryAcmeStore
from app.schemas.account import CustomerContact
from app.skills.base import SkillExecutionService, sanitize
from app.skills.customer import CustomerHealthCheckSkill
from app.tools.gateway import AcmeToolGateway


def user(*roles: str) -> AuthContext:
    return AuthContext(subject="u1", username="demo", roles=frozenset(roles or ("admin",)))


@pytest.mark.asyncio
async def test_health_score_uses_fixed_penalties_and_returns_factors():
    store = InMemoryAcmeStore()
    gateway = AcmeToolGateway(store)
    skill = CustomerHealthCheckSkill(gateway, today=lambda: date(2026, 7, 24))

    outcome = await skill.execute(user(), "Client X")

    assert outcome.result.score == 35
    assert outcome.result.classification == "red"
    assert {item.factor: item.penalty for item in outcome.result.factors} == {
        "churn_risk": 15,
        "renewal_within_30_days": 20,
        "critical_issue": 20,
        "multiple_open_issues": 10,
    }


def test_health_classification_boundaries_are_exact():
    assert CustomerHealthCheckSkill.classify(100) == "green"
    assert CustomerHealthCheckSkill.classify(90) == "green"
    assert CustomerHealthCheckSkill.classify(89) == "amber"
    assert CustomerHealthCheckSkill.classify(70) == "amber"
    assert CustomerHealthCheckSkill.classify(69) == "red"
    assert CustomerHealthCheckSkill.classify(0) == "red"


@pytest.mark.asyncio
async def test_missing_primary_contact_and_sla_are_scored():
    store = InMemoryAcmeStore()
    store.contacts = [
        CustomerContact(
            id=4, customer_id=3, name="Nora Chen", email="nora@clientz.example",
            role="VP Engineering", is_primary=False,
        )
    ]
    store.customer_products = []
    gateway = AcmeToolGateway(store)
    skill = CustomerHealthCheckSkill(gateway, today=lambda: date(2026, 7, 24))

    outcome = await skill.execute(user(), "Client Z")

    factors = {item.factor: item.penalty for item in outcome.result.factors}
    assert factors["churn_risk"] == 30
    assert factors["missing_primary_contact"] == 10
    assert factors["missing_sla"] == 10


@pytest.mark.asyncio
async def test_execution_service_persists_duration_output_trace_and_sanitizes():
    store = InMemoryAcmeStore()
    gateway = AcmeToolGateway(store)
    ticks = iter([10.0, 10.125])
    executor = SkillExecutionService(gateway, clock=lambda: next(ticks))
    skill = CustomerHealthCheckSkill(gateway, today=lambda: date(2026, 7, 24))

    run = await executor.run(
        user(), skill.name, {"customer_name": "Client X", "api_key": "secret-value"},
        lambda: skill.execute(user(), "Client X"),
    )

    execution = store.skill_executions[0]
    assert run.duration_ms == 125
    assert execution.duration_ms == 125
    assert execution.trace_id == run.trace_id
    assert execution.input["api_key"] == "[REDACTED]"
    assert execution.output["status"] == "succeeded"


@pytest.mark.asyncio
async def test_execution_failure_is_persisted_and_reraised():
    store = InMemoryAcmeStore()
    gateway = AcmeToolGateway(store)
    ticks = iter([1.0, 1.01])
    executor = SkillExecutionService(gateway, clock=lambda: next(ticks))

    async def fail():
        raise RuntimeError("controlled failure")

    with pytest.raises(RuntimeError, match="controlled failure"):
        await executor.run(user(), "failure_test", {"token": "do-not-store"}, fail)

    execution = store.skill_executions[0]
    assert execution.duration_ms == 10
    assert execution.input["token"] == "[REDACTED]"
    assert execution.output["status"] == "failed"
    assert execution.output["error"]["type"] == "RuntimeError"


def test_sanitize_redacts_nested_credentials():
    assert sanitize({"nested": {"access_token": "abc"}, "safe": "value"}) == {
        "nested": {"access_token": "[REDACTED]"}, "safe": "value",
    }
