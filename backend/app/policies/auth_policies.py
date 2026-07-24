"""Single source of truth for API authorization decisions."""

from app.auth.context import AuthContext

READ_ROLES = frozenset({"sales_user", "support_user", "operations_user", "admin"})
ISSUE_WRITE_ROLES = frozenset({"support_user", "operations_user", "admin"})
NEXT_ACTION_WRITE_ROLES = frozenset({"operations_user", "admin"})
APPROVAL_REVIEW_ROLES = frozenset({"operations_user", "admin"})
DEV_CONFIG_ROLES = frozenset({"admin"})


def has_any_role(user: AuthContext, allowed_roles: frozenset[str]) -> bool:
    return user.is_authenticated and bool(user.roles.intersection(allowed_roles))


def can_read_customer(user: AuthContext) -> bool:
    return has_any_role(user, READ_ROLES)


def can_update_issue(user: AuthContext) -> bool:
    return has_any_role(user, ISSUE_WRITE_ROLES)


def can_create_next_action(user: AuthContext) -> bool:
    return has_any_role(user, NEXT_ACTION_WRITE_ROLES)


def can_review_approval(user: AuthContext) -> bool:
    return has_any_role(user, APPROVAL_REVIEW_ROLES)


def can_manage_dev_config(user: AuthContext) -> bool:
    return has_any_role(user, DEV_CONFIG_ROLES)
