"""API contract and access control: route-permission walk, 401/403 shapes, EXEC redaction, KPIs, Pareto."""
import shutil

import pytest
from fastapi.testclient import TestClient

from zerotrace import auth, rbac
from zerotrace.api.main import create_app
from zerotrace.db import make_engine, session_scope

PW = "ChangeMe-demo1"


@pytest.fixture(scope="module")
def client(pipeline_base, tmp_path_factory):
    d = tmp_path_factory.mktemp("sec")
    shutil.copy(pipeline_base["db"], d / "s.db")
    url = f"sqlite:///{d / 's.db'}"
    eng = make_engine(url)
    with session_scope(eng) as s:
        for role in auth.ROLES:
            auth.create_user(s, role.lower(), PW, role)
    eng.dispose()
    app = create_app(url, pipeline_base["models"])
    with TestClient(app) as c:
        c.app_ref = app
        yield c


def hdr(client, role):
    t = client.post("/api/v1/auth/login", json={"username": role.lower(), "password": PW}).json()["token"]
    return {"authorization": f"Bearer {t}"}


def test_every_route_has_a_permission_and_the_walk_found_routes(client):
    assert rbac.assert_all_routes_have_permission(client.app_ref) > 50


def test_health_is_public_and_login_failure_has_the_error_contract(client):
    assert client.get("/api/v1/health").json()["status"] == "ok"
    r = client.post("/api/v1/auth/login", json={"username": "qm", "password": "wrong-password"})
    assert r.status_code == 401
    err = r.json()["error"]
    assert set(err) == {"code", "message", "details", "request_id"} and err["request_id"]


def test_no_token_and_bad_token_are_401(client):
    assert client.get("/api/v1/incidents").status_code == 401
    assert client.get("/api/v1/incidents", headers={"authorization": "Bearer nope"}).status_code == 401


def test_validation_error_uses_the_contract(client):
    r = client.post("/api/v1/complaints", headers=hdr(client, "CSA"), json={"source_id": ""})
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_failed"


def test_roles_without_permission_get_403(client):
    assert client.post("/api/v1/complaints", headers=hdr(client, "EXEC"),
                       json={"source_id": "X1", "received_at": "2025-01-01", "description": "x"}).status_code == 403
    assert client.get("/api/v1/audit", headers=hdr(client, "CSA")).status_code == 403
    assert client.get("/api/v1/config/policy", headers=hdr(client, "PS")).status_code == 403
    assert client.get("/api/v1/audit", headers=hdr(client, "QM")).json()["chain_ok"] is True


def test_exec_sees_no_customer_identity(client):
    p = client.get("/api/v1/analytics/pareto?dimension=customer", headers=hdr(client, "EXEC")).json()
    assert p["bars"] and all(b["key"].startswith("customer ") for b in p["bars"])
    q = client.get("/api/v1/analytics/pareto?dimension=customer", headers=hdr(client, "QM")).json()
    assert any(b["key"].startswith("CUST") for b in q["bars"])
    assert client.get("/api/v1/review-queue", headers=hdr(client, "EXEC")).status_code == 403


def test_pareto_reconciles_with_the_database_and_kpis_show_formulas(client):
    h = hdr(client, "QM")
    p = client.get("/api/v1/analytics/pareto?dimension=category", headers=h).json()
    assert p["reconciles"] and p["total"] == p["db_total"] > 0
    assert abs(p["bars"][-1]["cumulative_share"] - 1.0) < 1e-9
    k = {x["id"]: x for x in client.get("/api/v1/kpis", headers=h).json()["kpis"]}
    assert {"K1", "K3", "K6", "K7", "K8", "K9", "K10", "K11", "K12", "K14", "K17", "K19"} <= set(k)
    assert k["K1"]["denominator"] and k["K1"]["numerator"] and k["K1"]["formula"]
    assert k["K9"]["value"] is None and k["K9"]["available"] is False            # no data is not zero
    t = client.get("/api/v1/analytics/trends", headers=h).json()
    assert sum(x["count"] for x in t["series"]) == t["total"]
    assert client.get("/api/v1/analytics/chronic", headers=h).json()["rule"]["min_complaints"] == 3
def test_checklist_and_prediction_routes_enforce_roles(client):
    assert client.post("/api/v1/checklists/generate", headers=hdr(client, "PS"), json={"line": "L1"}).status_code == 403
    r = client.post("/api/v1/checklists/generate", headers=hdr(client, "QI"), json={"line": "NOPE"})
    assert r.status_code == 422
    assert client.post("/api/v1/checklists/x/publish", headers=hdr(client, "QI")).status_code == 403
    p = client.get("/api/v1/analytics/predictions", headers=hdr(client, "EXEC"))
    assert p.status_code == 200 and p.json()["label"] in (
        "better than baseline", "not better than baseline", "not enough history to model")
def test_risk_ranking_route_is_readable_by_exec_and_shows_its_rule(client):
    r = client.get("/api/v1/analytics/risk-ranking", headers=hdr(client, "EXEC"))
    assert r.status_code == 200
    j = r.json()
    assert set(j) >= {"weights", "rule", "products", "lines", "suppliers"} and j["products"]
    assert client.get("/api/v1/analytics/risk-ranking").status_code in (401, 403)
