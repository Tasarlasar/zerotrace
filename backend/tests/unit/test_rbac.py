import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from zerotrace import auth, rbac
from zerotrace.db import session_scope
from zerotrace.errors import PermissionDenied, install_error_handlers

# Negative permission tests from the TRD 13.1 matrix: (role, permission) that must be denied.
DENIED = [
    ("DA", "remedy.approve.0"), ("DA", "containment.approve"), ("DA", "cause.verify"),
    ("QI", "containment.approve"), ("QI", "capa.approve"), ("QI", "hypothesis.verify"),
    ("QI", "remedy.approve.1"), ("PS", "incident.view"), ("PS", "complaint.view_pii"),
    ("PS", "remedy.approve.1"), ("CSA", "remedy.approve.2"), ("CSA", "remedy.approve.3"),
    ("CSA", "containment.approve"), ("CSA", "risk.config"), ("EXEC", "complaint.view_pii"),
    ("EXEC", "complaint.view"), ("EXEC", "remedy.approve.0"), ("QM", "import.write"),
    ("QM", "users.manage"), ("DA", "audit.read.nothing"),
]
ALLOWED = [
    ("QM", "containment.approve"), ("QM", "cause.verify"), ("QM", "remedy.approve.3"),
    ("QM", "risk.config"), ("CSA", "remedy.approve.1"), ("CSA", "remedy.propose.2"),
    ("QI", "hypothesis.write"), ("DA", "import.write"), ("DA", "users.manage"),
    ("EXEC", "dashboard.read"), ("PS", "task.complete"),
]


@pytest.mark.parametrize(("role", "perm"), DENIED)
def test_denied(role, perm):
    assert not rbac.can(role, perm)
    with pytest.raises(PermissionDenied):
        rbac.assert_permitted(role, perm)


@pytest.mark.parametrize(("role", "perm"), ALLOWED)
def test_allowed(role, perm):
    assert rbac.can(role, perm)


def test_unknown_role_and_permission_denied_by_default():
    assert not rbac.can("HACKER", "dashboard.read")
    assert not rbac.can("QM", "does.not.exist")


def test_every_role_is_defined():
    assert set(rbac.PERMISSIONS) == set(auth.ROLES)


def test_no_self_approval():
    with pytest.raises(PermissionDenied):
        rbac.assert_not_self_approval("csa1", "csa1")
    rbac.assert_not_self_approval("csa1", "qm1")
    rbac.assert_not_self_approval(None, "qm1")


def _app(engine):
    app = FastAPI()
    app.state.engine = engine
    install_error_handlers(app)

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.post("/containment", dependencies=[rbac.require("containment.approve")])
    def containment():
        return {"approved": True}

    return app


def test_route_enforcement_end_to_end(engine):
    with session_scope(engine) as s:
        auth.create_user(s, "qm1", "correct-horse", "QM")
        auth.create_user(s, "da1", "correct-horse", "DA")
        qm = auth.login(s, "qm1", "correct-horse")
        da = auth.login(s, "da1", "correct-horse")
    client = TestClient(_app(engine))
    assert client.get("/health").status_code == 200
    r = client.post("/containment")
    assert r.status_code == 401 and r.json()["error"]["code"] == "authentication_failed"
    r = client.post("/containment", headers={"Authorization": f"Bearer {da}"})
    assert r.status_code == 403
    assert set(r.json()["error"]) == {"code", "message", "details", "request_id"}
    assert client.post("/containment", headers={"Authorization": f"Bearer {qm}"}).status_code == 200


def test_assert_all_routes_have_permission_catches_open_route(engine):
    app = _app(engine)

    @app.get("/secret")
    def secret():
        return {}

    with pytest.raises(AssertionError, match="/secret"):
        rbac.assert_all_routes_have_permission(app)
