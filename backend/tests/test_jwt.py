from app.auth.jwt import context_from_claims, roles_from_claims


def test_keycloak_realm_and_resource_roles_are_normalized():
    claims = {
        "sub": "abc", "preferred_username": "support.demo",
        "realm_access": {"roles": ["support_user"]},
        "resource_access": {"acme-api": {"roles": ["admin"]}},
    }
    assert roles_from_claims(claims) == frozenset({"support_user", "admin"})
    context = context_from_claims(claims)
    assert context.username == "support.demo"
    assert context.subject == "abc"
