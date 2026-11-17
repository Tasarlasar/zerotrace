"""Role-based access control, deny by default (NFR-009). Matrix from TRD 13.1."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, FastAPI, Request
from fastapi.routing import APIRoute

from zerotrace import auth
from zerotrace.errors import AuthenticationFailed, PermissionDenied

PERMISSIONS: dict[str, set[str]] = {
    "QM": {
        "complaint.view", "complaint.view_pii", "incident.view", "incident.write",
        "containment.approve", "cause.verify", "capa.approve", "incident.close",
        "hypothesis.write", "hypothesis.verify", "evidence.write",
        "remedy.approve.0", "remedy.approve.1", "remedy.approve.2", "remedy.approve.3",
        "remedy.approve.S", "risk.config", "policy.write", "audit.read", "dashboard.read",
        "incident.confirm", "incident.view_line", "task.complete", "task.assign", "capa.write",
        "library.write", "library.approve", "remedy.propose", "remedy.waive", "remedy.manage",
        "message.approve", "message.send_approved", "safety.acknowledge", "task.notify",
        "batch.confirm", "resolution.view", "library.view", "config.view", "checklist.publish",
    },
    "QI": {
        "complaint.view", "complaint.view_pii", "incident.view", "incident.write",
        "hypothesis.write", "evidence.write", "dashboard.read",
        "task.complete", "task.assign", "capa.write", "batch.confirm", "resolution.view",
    },
    "PS": {
        "complaint.view", "incident.view_line", "evidence.write_own_task", "task.complete",
        "dashboard.read",
    },
    "CSA": {
        "complaint.view", "complaint.view_pii", "complaint.write", "incident.view_customer",
        "remedy.approve.0", "remedy.approve.1", "remedy.propose.2", "remedy.propose.3",
        "remedy.propose", "remedy.manage", "message.approve", "message.send_approved",
        "dashboard.read", "batch.confirm", "resolution.view",
    },
    "EXEC": {"incident.view_summary", "dashboard.read"},
    "DA": {
        "complaint.view", "complaint.view_pii", "import.write", "mapping.write",
        "taxonomy.write", "users.manage", "audit.read", "dashboard.read",
    },
}

PUBLIC_PATHS = {"/health", "/auth/login", "/openapi.json", "/docs", "/docs/oauth2-redirect",
                "/redoc", "/api/v1/health", "/api/v1/auth/login"}


def can(role: str, permission: str) -> bool:
    return permission in PERMISSIONS.get(role, set())


def assert_permitted(role: str, permission: str) -> None:
    if not can(role, permission):
        raise PermissionDenied(f"role {role} lacks permission {permission}")


def assert_not_self_approval(proposer: str | None, approver: str) -> None:
    """Separation of duties: nobody approves their own proposal."""
    if proposer is not None and proposer == approver:
        raise PermissionDenied("a person cannot approve their own proposal")


def require(permission: str) -> Callable:
    """FastAPI dependency factory. Expects app.state.engine and a Bearer token."""

    def dep(request: Request):
        from zerotrace.db import session_scope

        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            raise AuthenticationFailed("missing bearer token")
        with session_scope(request.app.state.engine) as s:
            user = auth.authenticate(s, header[7:].strip())
            assert_permitted(user.role, permission)
            return {"id": user.id, "username": user.username, "role": user.role}

    dep.required_permission = permission  # type: ignore[attr-defined]
    return Depends(dep)


def _has_permission_dep(route: APIRoute) -> bool:
    def walk(dependant) -> bool:
        for sub in dependant.dependencies:
            if hasattr(sub.call, "required_permission") or walk(sub):
                return True
        return False

    return walk(route.dependant)


def iter_api_routes(routes, prefix: str = ""):
    """Yield (full_path, APIRoute), looking inside routers added with include_router (newer FastAPI
    keeps them as one wrapper object whose routes live on `original_router`)."""
    for r in routes:
        if isinstance(r, APIRoute):
            yield prefix + r.path, r
        elif hasattr(r, "original_router"):
            yield from iter_api_routes(r.original_router.routes, prefix + r.include_context.prefix)


def assert_all_routes_have_permission(app: FastAPI) -> int:
    """Fail if any non-public route lacks a require() dependency. Returns the routes checked, so a
    caller can assert the walk actually found routes."""
    found = list(iter_api_routes(app.routes))
    missing = [path for path, r in found if path not in PUBLIC_PATHS and not _has_permission_dep(r)]
    if missing:
        raise AssertionError(f"routes without permission dependency: {missing}")
    return len(found)
