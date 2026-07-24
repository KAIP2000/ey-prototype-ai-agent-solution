import pytest

from app.agents.runtime import AcmeAgent
from app.agents.tool_selector import LLMToolSelector
from app.auth.context import AuthContext
from app.db.in_memory import InMemoryAcmeStore
from app.dev.defaults import default_runtime_configuration
from app.dev.runtime import ConfiguredToolGateway
from app.memory.session_memory import SessionMemory
from app.schemas.chat import ChatRequest
from app.tools.gateway import AcmeToolGateway


class ModelSelectingLLM:
    api_key = "configured-for-test"

    async def generate_json(self, _prompt, _schema):
        return {
            "skill_name": "customer_health_check",
            "arguments": {"customer_name": "Client X"},
            "selected_tools": [
                "customer.lookup",
                "issues.open",
                "subscription.lookup",
                "customer_products.lookup",
                "contacts.lookup",
            ],
            "reason": "The request asks for account condition and risk.",
        }

    async def generate(self, _prompt):
        return ""


def enabled_configuration():
    configuration = default_runtime_configuration()
    configuration.model.enabled = True
    configuration.model.secret_ref = "GEMINI_API_KEY"
    return configuration


@pytest.mark.asyncio
async def test_enabled_model_selects_workflow_without_regex_trigger():
    agent = AcmeAgent(
        AcmeToolGateway(InMemoryAcmeStore()),
        memory=SessionMemory(),
        llm=ModelSelectingLLM(),
        runtime_config=enabled_configuration(),
    )

    response = await agent.chat(
        AuthContext(
            subject="u1", username="admin.demo", roles=frozenset({"admin"}),
        ),
        ChatRequest(
            session_id="llm-route",
            # This contains none of the deterministic router's health trigger patterns.
            message="Assess how this account is doing for Client X",
        ),
    )

    assert response.skill_name == "customer_health_check"
    assert "customer.lookup" in response.tool_calls
    assert response.structured_result["customer"]["name"] == "Client X"
    assert agent.last_decision.reason.startswith("The request asks")
    assert response.planned_tools == agent.last_decision.selected_tools


@pytest.mark.asyncio
async def test_model_tool_plan_controls_optional_issue_triage_calls():
    class MinimalTriageLLM:
        api_key = "configured-for-test"

        async def generate_json(self, _prompt, _schema):
            return {
                "skill_name": "issue_triage",
                "arguments": {"issue_id": 2},
                "selected_tools": ["issue.lookup", "issue.updates"],
                "reason": "The user asked for issue history, not existing actions.",
            }

        async def generate(self, _prompt):
            return ""

    configuration = enabled_configuration()
    gateway = ConfiguredToolGateway(
        AcmeToolGateway(InMemoryAcmeStore()),
        configuration,
    )
    agent = AcmeAgent(
        gateway,
        memory=SessionMemory(),
        llm=MinimalTriageLLM(),
        runtime_config=configuration,
    )

    response = await agent.chat(
        AuthContext(
            subject="u1", username="admin.demo", roles=frozenset({"admin"}),
        ),
        ChatRequest(
            session_id="planned-triage",
            message="Walk me through the history of issue #2",
        ),
    )

    assert response.planned_tools == ["issue.lookup", "issue.updates"]
    assert response.tool_calls == ["issue.lookup", "issue.updates"]
    assert "issue.summary" not in response.tool_calls
    assert "next_actions.lookup" not in response.tool_calls


@pytest.mark.asyncio
async def test_model_cannot_plan_tool_outside_selected_workflow():
    class OverreachingLLM:
        api_key = "configured-for-test"

        async def generate_json(self, _prompt, _schema):
            return {
                "skill_name": "issue_triage",
                "arguments": {"issue_id": 2},
                "selected_tools": [
                    "issue.lookup",
                    "issue.updates",
                    "next_action.create",
                ],
                "reason": "overreaching plan",
            }

    selector = LLMToolSelector(OverreachingLLM(), enabled_configuration())

    with pytest.raises(ValueError, match="outside the workflow allowlist"):
        await selector.select("Review issue #2")


@pytest.mark.asyncio
async def test_enabled_model_failure_does_not_fall_back_to_regex():
    class FailingLLM:
        api_key = "configured-for-test"

        async def generate_json(self, _prompt, _schema):
            raise RuntimeError("provider unavailable")

    selector = LLMToolSelector(FailingLLM(), enabled_configuration())

    with pytest.raises(RuntimeError, match="provider unavailable"):
        await selector.select("Run a health check for Client X")


@pytest.mark.asyncio
async def test_enabled_model_without_key_does_not_fall_back_to_regex():
    class MissingKeyLLM:
        api_key = ""

    selector = LLMToolSelector(MissingKeyLLM(), enabled_configuration())

    with pytest.raises(RuntimeError, match="configured API key"):
        await selector.select("Run a health check for Client X")


@pytest.mark.asyncio
async def test_model_cannot_select_an_unavailable_workflow():
    class InventingLLM:
        api_key = "configured-for-test"

        async def generate_json(self, _prompt, _schema):
            return {
                "skill_name": "delete_customer",
                "arguments": {"customer_name": "Client X"},
                "reason": "invented",
            }

    selector = LLMToolSelector(InventingLLM(), enabled_configuration())

    with pytest.raises(ValueError, match="unavailable workflow"):
        await selector.select("Delete Client X")
