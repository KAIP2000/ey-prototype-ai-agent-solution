from fastapi.testclient import TestClient

from app.auth.context import AuthContext
from app.auth.dependencies import get_current_user
from app.main import create_app


def client_for(*roles: str) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: AuthContext(subject="u1", username="demo", roles=frozenset(roles))
    return TestClient(app)


def test_health_and_authenticated_me_are_structured():
    client = client_for("sales_user")
    health = client.get("/api/health")
    assert health.status_code == 200
    assert set(health.json()["services"]) == {"backend", "postgres", "redis", "keycloak", "mcp"}
    response = client.get("/api/me")
    assert response.status_code == 200
    assert response.json()["allowed_actions"] == ["read_customer", "run_skills", "create_approval"]


def test_route_role_matrix_and_audit_events():
    sales = client_for("sales_user")
    assert sales.patch("/api/issues/1", json={"status": "in_progress", "update_text": "Trying"}).status_code == 403
    support = client_for("support_user")
    assert support.patch("/api/issues/1", json={"status": "in_progress", "update_text": "Trying"}).status_code == 200
    assert support.post("/api/next-actions", json={"issue_id": 1, "recommendation": "Call"}).status_code == 403
    admin = client_for("admin")
    assert admin.post("/api/next-actions", json={"issue_id": 1, "recommendation": "Call"}).status_code == 200


def test_chat_write_skills_enforce_role_matrix():
    issue_prompt = (
        "Update issue #2 to resolved with note: Customer confirmed service recovery"
    )
    next_action_prompt = (
        "Create a next action for issue #2: Schedule the RCA review with the customer"
    )

    sales = client_for("sales_user")
    denied_issue = sales.post(
        "/api/chat",
        json={"session_id": "sales-issue", "message": issue_prompt},
    )
    denied_action = sales.post(
        "/api/chat",
        json={"session_id": "sales-action", "message": next_action_prompt},
    )
    assert denied_issue.status_code == 403
    assert denied_issue.json()["detail"] == "Not authorized to invoke issue.update"
    assert denied_action.status_code == 403
    assert denied_action.json()["detail"] == "Not authorized to invoke next_action.create"

    support = client_for("support_user")
    updated = support.post(
        "/api/chat",
        json={"session_id": "support-issue", "message": issue_prompt},
    )
    denied_support_action = support.post(
        "/api/chat",
        json={"session_id": "support-action", "message": next_action_prompt},
    )
    assert updated.status_code == 200
    assert updated.json()["skill_name"] == "issue_update"
    assert updated.json()["structured_result"]["issue"]["status"] == "resolved"
    assert denied_support_action.status_code == 403

    for role in ("operations_user", "admin"):
        client = client_for(role)
        updated = client.post(
            "/api/chat",
            json={"session_id": f"{role}-issue", "message": issue_prompt},
        )
        created = client.post(
            "/api/chat",
            json={"session_id": f"{role}-action", "message": next_action_prompt},
        )
        assert updated.status_code == 200
        assert updated.json()["skill_name"] == "issue_update"
        assert created.status_code == 200
        assert created.json()["skill_name"] == "next_action_create"
        assert created.json()["structured_result"]["issue_id"] == 2


def test_chat_is_grounded_and_escalation_output_is_validated():
    client = client_for("admin")
    response = client.post("/api/chat", json={"session_id": "s1", "message": "Create an escalation summary for Client X"})
    assert response.status_code == 200
    payload = response.json()
    assert "Client X" in payload["answer"]
    assert "customer.lookup" in payload["tool_calls"]
    assert "issue:2" in payload["citations"]
    assert any(event["action"] == "chat" for event in client.app.state.gateway.store.audit_logs)


def test_chat_reuses_customer_from_user_scoped_session_memory():
    client = client_for("admin")
    first = client.post(
        "/api/chat",
        json={"session_id": "follow-up", "message": "Show open issues for Client X"},
    )
    follow_up = client.post(
        "/api/chat",
        json={"session_id": "follow-up", "message": "Run a health check"},
    )

    assert first.status_code == 200
    assert follow_up.status_code == 200
    assert follow_up.json()["skill_name"] == "customer_health_check"
    assert follow_up.json()["structured_result"]["customer"]["id"] == 1


def test_chat_returns_the_provider_error_detail():
    client = client_for("admin")

    async def failing_chat(*_args, **_kwargs):
        raise RuntimeError("Model quota exceeded")

    client.app.state.agent.chat = failing_chat
    response = client.post(
        "/api/chat",
        json={"session_id": "s1", "message": "Show open issues for Client X"},
        headers={"Origin": "http://localhost:3000"},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "Model quota exceeded"
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_all_nine_skills_route_and_persist_executions():
    client = client_for("admin")
    prompts = [
        "Create an escalation summary for Client X",
        "Show the Customer 360 view for Client X",
        "Prepare an executive briefing for Client X",
        "Run a health check for Client X",
        "Triage issue #2",
        "Draft outreach about the renewal for Client X",
        "Create an escalation approval plan for Client X",
        "Update issue #2 to in progress with note: Investigation is continuing",
        "Create a next action for issue #2: Schedule the RCA review",
    ]
    names = [
        "customer_escalation_summary", "customer_360", "executive_briefing",
        "customer_health_check", "issue_triage", "customer_outreach_approval",
        "escalation_approval", "issue_update", "next_action_create",
    ]

    for prompt, name in zip(prompts, names):
        response = client.post("/api/chat", json={"session_id": name, "message": prompt})
        assert response.status_code == 200
        assert response.json()["skill_name"] == name
        assert response.json()["execution_id"] is not None
        assert response.json()["duration_ms"] >= 0

    assert len(client.app.state.gateway.store.skill_executions) == 9


def test_approval_lifecycle_and_rbac():
    admin = client_for("admin")
    response = admin.post(
        "/api/chat",
        json={"session_id": "a1", "message": "Draft outreach about renewal for Client X"},
    )
    approval = response.json()["approval"]
    approval_id = approval["id"]

    approved = admin.patch(f"/api/approvals/{approval_id}", json={"action": "approve"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["payload"]["delivery_status"] == "sent"
    assert "Email sent to" in approved.json()["payload"]["delivery_message"]
    invalid = admin.patch(f"/api/approvals/{approval_id}", json={"action": "reject", "review_note": "Too late"})
    assert invalid.status_code == 409

    sales = client_for("sales_user")
    created = sales.post(
        "/api/chat",
        json={"session_id": "a2", "message": "Draft outreach about renewal for Client X"},
    ).json()["approval"]
    approved_by_creator = sales.patch(f"/api/approvals/{created['id']}", json={"action": "approve"})
    assert approved_by_creator.status_code == 200
    assert approved_by_creator.json()["status"] == "approved"
    assert approved_by_creator.json()["payload"]["delivery_status"] == "sent"


def test_determine_escalation_routes_to_human_approval():
    client = client_for("sales_user")
    response = client.post(
        "/api/chat",
        json={"session_id": "determine", "message": "Determine whether Client X should be escalated."},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["skill_name"] == "escalation_approval"
    assert payload["approval"]["status"] == "pending"
    assert "Risk level:" in payload["answer"]

    completed = client.patch(
        f"/api/approvals/{payload['approval']['id']}", json={"action": "approve"},
    )
    assert completed.status_code == 200
    assert completed.json()["payload"]["execution_status"] == "initiated"


def test_outreach_uses_grounded_values_without_placeholders():
    client = client_for("sales_user")
    response = client.post(
        "/api/chat",
        json={
            "session_id": "grounded-outreach",
            "message": (
                "Draft a customer outreach email for Client X regarding their upcoming renewal "
                "in 14 days. Include current ARR, open issues, customer health score, and "
                "recommended next steps."
            ),
        },
    )
    assert response.status_code == 200
    payload = response.json()
    draft = payload["approval"]["payload"]
    assert draft["topic"] == "their upcoming renewal in 14 days"
    assert "$450,000.00" in draft["body"]
    assert f"{draft['health_score']}/100" in draft["body"]
    assert "[Insert" not in draft["body"]


def test_approval_changes_edit_and_reject_lifecycle():
    admin = client_for("admin")
    approval = admin.post(
        "/api/chat",
        json={"session_id": "a3", "message": "Create an escalation approval plan for Client X"},
    ).json()["approval"]

    changes = admin.patch(
        f"/api/approvals/{approval['id']}",
        json={"action": "request_changes", "review_note": "Add an executive owner."},
    )
    assert changes.status_code == 200
    assert changes.json()["status"] == "changes_requested"

    payload = {**changes.json()["payload"], "executive_owner": "Avery Stone"}
    edited = admin.patch(
        f"/api/approvals/{approval['id']}",
        json={"action": "edit", "payload": payload},
    )
    assert edited.status_code == 200
    assert edited.json()["status"] == "pending"
    assert edited.json()["review_note"] is None

    rejected = admin.patch(
        f"/api/approvals/{approval['id']}",
        json={"action": "reject", "review_note": "Use the incident process instead."},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    missing_note = admin.patch(
        "/api/approvals/999", json={"action": "request_changes"},
    )
    assert missing_note.status_code == 422
