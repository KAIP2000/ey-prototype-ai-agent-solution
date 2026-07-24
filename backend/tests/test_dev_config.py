from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from app.auth.context import AuthContext
from app.auth.dependencies import get_current_user
from app.db.in_memory import InMemoryAcmeStore
from app.dev.defaults import default_runtime_configuration
from app.dev.evaluator import BuiltInRegressionEvaluator
from app.dev.repository import InMemoryControlPlane, in_memory_human_actions
from app.main import create_app


class PassingEvaluator:
    async def evaluate(self, _baseline, _candidate):
        return "passed", {
            "passed": True, "quality_passed": True, "latency_passed": True,
            "latency_delta_percent": 0, "checks": [],
        }


def client_for(*roles: str) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthContext(
        subject="u1", username="admin.demo", roles=frozenset(roles),
    )
    app.state.evaluation_runner.evaluator = PassingEvaluator()
    return TestClient(app)


@pytest.mark.asyncio
async def test_default_bootstrap_is_idempotent():
    repository = InMemoryControlPlane()
    first = await repository.bootstrap()
    second = await repository.bootstrap()
    assert first.id == second.id
    assert len(await repository.versions()) == 1
    assert second.status == "active"


def test_dev_endpoints_are_admin_only():
    sales = client_for("sales_user")
    assert sales.get("/api/dev/overview").status_code == 403
    assert sales.post("/api/dev/candidates", json={}).status_code == 403

    admin = client_for("admin")
    response = admin.get("/api/dev/overview")
    assert response.status_code == 200
    assert response.json()["active_version"]["version"] == 1


def test_admin_overview_tracks_human_action_outcomes_without_tool_duplicates():
    client = client_for("admin")
    outreach = client.post(
        "/api/chat",
        json={"session_id": "outreach", "message": "Draft outreach about renewal for Client X"},
    ).json()["approval"]
    escalation = client.post(
        "/api/chat",
        json={
            "session_id": "escalation",
            "message": "Create an escalation approval plan for Client X",
        },
    ).json()["approval"]
    revised = client.post(
        "/api/chat",
        json={
            "session_id": "revised",
            "message": "Create an escalation approval plan for Client X",
        },
    ).json()["approval"]

    assert client.patch(
        f"/api/approvals/{outreach['id']}", json={"action": "approve"},
    ).status_code == 200
    assert client.patch(
        f"/api/approvals/{escalation['id']}", json={"action": "approve"},
    ).status_code == 200
    for note in ("Add an owner.", "Add a response date."):
        changed = client.patch(
            f"/api/approvals/{revised['id']}",
            json={"action": "request_changes", "review_note": note},
        )
        assert changed.status_code == 200
        edited = client.patch(
            f"/api/approvals/{revised['id']}",
            json={"action": "edit", "payload": changed.json()["payload"]},
        )
        assert edited.status_code == 200
    assert client.patch(
        f"/api/approvals/{revised['id']}",
        json={"action": "reject", "review_note": "Do not proceed."},
    ).status_code == 200

    overview = client.get("/api/dev/overview")
    assert overview.status_code == 200
    human_actions = overview.json()["human_actions"]
    assert human_actions["totals"] == {
        "emails_sent": 1,
        "escalations_initiated": 1,
        "rejected": 1,
        "changes_requested": 2,
    }
    assert [item["outcome"] for item in human_actions["recent"]] == [
        "rejected", "changes_requested", "changes_requested",
        "escalation_initiated", "email_sent",
    ]
    email = human_actions["recent"][-1]
    assert email["skill_name"] == "customer_outreach_approval"
    assert email["customer_name"] == "Client X"
    assert email["requested_by"] == "admin.demo"
    assert email["acted_by"] == "admin.demo"
    assert email["recipient"] == "jane.smith@clientx.example"
    assert email["subject"]
    escalation_event = human_actions["recent"][-2]
    assert escalation_event["risk_level"] == "critical"
    assert len(human_actions["recent"]) == 5


def test_human_action_activity_is_capped_at_newest_fifty_events():
    store = InMemoryAcmeStore()
    for index in range(55):
        approval = store.create_approval(
            "escalation", 1, {"risk_level": "high", "index": index}, "requester",
        )
        store.transition_approval(
            approval.id, "request_changes", "reviewer", f"Revision {index}",
        )

    overview = in_memory_human_actions(store)

    assert overview.totals.changes_requested == 55
    assert len(overview.recent) == 50
    assert overview.recent[0].approval_id == 55
    assert overview.recent[-1].approval_id == 6


def test_draft_revision_validation_submit_and_manual_promotion():
    client = client_for("admin")
    detail = client.post("/api/dev/candidates", json={}).json()
    candidate = detail["candidate"]
    configuration = deepcopy(candidate["configuration"])
    configuration["prompts"]["global_system"] += " Keep answers short."

    saved = client.patch(
        f"/api/dev/candidates/{candidate['id']}",
        json={"revision": candidate["revision"], "configuration": configuration},
    )
    assert saved.status_code == 200
    assert saved.json()["candidate"]["revision"] == 2
    assert "prompts" in saved.json()["diff"]["changed_sections"]

    stale = client.patch(
        f"/api/dev/candidates/{candidate['id']}",
        json={"revision": 1, "configuration": configuration},
    )
    assert stale.status_code == 409

    submitted = client.post(f"/api/dev/candidates/{candidate['id']}/submit")
    assert submitted.status_code == 202
    assert submitted.json()["status"] == "passed"
    assert client.patch(
        f"/api/dev/candidates/{candidate['id']}",
        json={"revision": 2, "configuration": configuration},
    ).status_code == 409

    promoted = client.post(f"/api/dev/candidates/{candidate['id']}/promote")
    assert promoted.status_code == 200
    assert promoted.json()["active_version"]["version"] == 2


def test_stale_baseline_cannot_be_promoted():
    client = client_for("admin")
    first = client.post("/api/dev/candidates", json={}).json()["candidate"]
    second = client.post("/api/dev/candidates", json={}).json()["candidate"]
    assert client.post(f"/api/dev/candidates/{first['id']}/submit").json()["status"] == "passed"
    assert client.post(f"/api/dev/candidates/{second['id']}/submit").json()["status"] == "passed"
    assert client.post(f"/api/dev/candidates/{first['id']}/promote").status_code == 200
    stale = client.post(f"/api/dev/candidates/{second['id']}/promote")
    assert stale.status_code == 409
    assert "baseline changed" in stale.json()["detail"]


def test_promoted_routing_applies_to_next_request_in_existing_session():
    client = client_for("admin")
    before = client.post(
        "/api/chat",
        json={"session_id": "same-session", "message": "Pulse for Client X"},
    )
    assert before.json()["skill_name"] is None

    detail = client.post("/api/dev/candidates", json={}).json()
    candidate = detail["candidate"]
    configuration = deepcopy(candidate["configuration"])
    configuration["skills"]["customer_health_check"]["trigger_patterns"].append(
        r"\bpulse\b",
    )
    saved = client.patch(
        f"/api/dev/candidates/{candidate['id']}",
        json={"revision": candidate["revision"], "configuration": configuration},
    )
    assert saved.status_code == 200
    assert client.post(f"/api/dev/candidates/{candidate['id']}/submit").json()["status"] == "passed"
    assert client.post(f"/api/dev/candidates/{candidate['id']}/promote").status_code == 200

    after = client.post(
        "/api/chat",
        json={"session_id": "same-session", "message": "Pulse for Client X"},
    )
    assert after.status_code == 200
    assert after.json()["skill_name"] == "customer_health_check"


@pytest.mark.asyncio
async def test_latency_above_ten_percent_fails_gate(monkeypatch):
    evaluator = BuiltInRegressionEvaluator(check_mcp_contract=False)
    calls = 0

    async def fake_suite(_configuration):
        nonlocal calls
        calls += 1
        timing = 100.0 if calls == 1 else 111.0
        return [{"name": "quality", "passed": True, "detail": ""}], [timing]

    monkeypatch.setattr(evaluator, "_run_suite", fake_suite)
    configuration = default_runtime_configuration()
    configuration.model.enabled = False
    status, results = await evaluator.evaluate(configuration, configuration)
    assert status == "failed"
    assert results["quality_passed"]
    assert not results["latency_passed"]
    assert results["latency_delta_percent"] == 11.0
