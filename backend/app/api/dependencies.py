from fastapi import Depends, HTTPException, status

from app.auth.context import AuthContext
from app.auth.dependencies import get_current_user
from app.policies.auth_policies import (
    can_create_next_action, can_manage_dev_config, can_read_customer,
    can_review_approval, can_update_issue,
)


def require_read(user: AuthContext = Depends(get_current_user)) -> AuthContext:
    if not can_read_customer(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer read permission required")
    return user


def require_issue_write(user: AuthContext = Depends(get_current_user)) -> AuthContext:
    if not can_update_issue(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Issue update permission required")
    return user


def require_next_action_write(user: AuthContext = Depends(get_current_user)) -> AuthContext:
    if not can_create_next_action(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Next-action creation permission required")
    return user


def require_approval_review(user: AuthContext = Depends(get_current_user)) -> AuthContext:
    if not can_review_approval(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Approval review permission required")
    return user


def require_dev_config(user: AuthContext = Depends(get_current_user)) -> AuthContext:
    if not can_manage_dev_config(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin dev-configuration permission required",
        )
    return user
