from __future__ import annotations

from collections.abc import Callable
from typing import cast

from fastapi import HTTPException, Request

from app.security.auth import Permission, Principal


def require_permission(permission: Permission) -> Callable[[Request], Principal]:
    """Create a route-level permission dependency.

    Authentication and active-membership validation are performed by the request
    middleware. Authorization remains explicit on every route so newly added
    endpoints cannot silently inherit an unrelated default permission.
    """

    def dependency(request: Request) -> Principal:
        principal_value = getattr(request.state, "principal", None)
        if principal_value is None:
            raise HTTPException(
                status_code=401,
                detail="authentication context is unavailable",
            )
        principal = cast(Principal, principal_value)
        if not principal.allows(permission):
            raise HTTPException(
                status_code=403,
                detail=f"Permission {permission.value} is required.",
            )
        return principal

    return dependency
