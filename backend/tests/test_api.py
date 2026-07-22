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
    assert response.json()["allowed_actions"] == ["read_customer"]


def test_route_role_matrix_and_audit_events():
    sales = client_for("sales_user")
    assert sales.patch("/api/issues/1", json={"status": "in_progress", "update_text": "Trying"}).status_code == 403
    support = client_for("support_user")
    assert support.patch("/api/issues/1", json={"status": "in_progress", "update_text": "Trying"}).status_code == 200
    assert support.post("/api/next-actions", json={"issue_id": 1, "recommendation": "Call"}).status_code == 403
    admin = client_for("admin")
    assert admin.post("/api/next-actions", json={"issue_id": 1, "recommendation": "Call"}).status_code == 200


def test_chat_is_grounded_and_escalation_output_is_validated():
    client = client_for("admin")
    response = client.post("/api/chat", json={"session_id": "s1", "message": "Create an escalation summary for Client X"})
    assert response.status_code == 200
    payload = response.json()
    assert "Client X" in payload["answer"]
    assert "customer.lookup" in payload["tool_calls"]
    assert "issue:2" in payload["citations"]
    assert any(event["action"] == "chat" for event in client.app.state.gateway.store.audit_logs)
