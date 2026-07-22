"""Keycloak token verification and claim normalization."""

from typing import Any

import jwt
from jwt import PyJWKClient

from app.auth.context import AuthContext
from app.config import settings


class TokenValidationError(ValueError):
    pass


def roles_from_claims(claims: dict[str, Any]) -> frozenset[str]:
    realm_roles = claims.get("realm_access", {}).get("roles", [])
    resource_roles = claims.get("resource_access", {}).get(settings.keycloak_audience, {}).get("roles", [])
    return frozenset(str(role) for role in [*realm_roles, *resource_roles])


def context_from_claims(claims: dict[str, Any]) -> AuthContext:
    subject = claims.get("sub")
    if not subject:
        raise TokenValidationError("Token is missing subject")
    return AuthContext(
        subject=str(subject),
        username=str(claims.get("preferred_username") or claims.get("email") or subject),
        email=claims.get("email"),
        roles=roles_from_claims(claims),
    )


def validate_bearer_token(token: str) -> AuthContext:
    try:
        key = PyJWKClient(settings.keycloak_jwks_url).get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=settings.keycloak_audience,
            issuer=settings.keycloak_issuer,
        )
        return context_from_claims(claims)
    except (jwt.PyJWTError, ValueError) as exc:
        raise TokenValidationError("Invalid or expired bearer token") from exc
