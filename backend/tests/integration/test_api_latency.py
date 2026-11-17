"""NFR-002 latency on the full 24,000-complaint database (slow). Run: `pytest -m slow tests/integration/test_api_latency.py -s`.
Uses data/zerotrace.db and data/models as produced by `make prepare`; skipped if they are absent or smaller than 24,000."""
import shutil
import statistics
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from zerotrace import config
from zerotrace.api.main import create_app
from zerotrace.db import make_engine, session_scope
from zerotrace.models import Complaint

pytestmark = pytest.mark.slow
PW = "ChangeMe-demo1"
RUNS = 20
@pytest.fixture(scope="module")
def client(tmp_path_factory):
    src = config.DATA_DIR / "zerotrace.db"
    if not src.exists() or not (config.DATA_DIR / "models").exists():
        pytest.skip("full-volume database not prepared (make prepare)")
    d = tmp_path_factory.mktemp("lat")
    shutil.copy(src, d / "l.db")
    url = f"sqlite:///{d / 'l.db'}"
    eng = make_engine(url)
    with session_scope(eng) as s:
        n = s.scalar(select(func.count()).select_from(Complaint))
        if n < 24000 - 100:
            pytest.skip(f"database has {n} complaints, need about 24,000")
    eng.dispose()
    with TestClient(create_app(url, config.DATA_DIR / "models")) as c:
        yield c
def _p95(client, path, headers):
    ts = []
    for _ in range(RUNS):
        t = time.perf_counter()
        r = client.get(path, headers=headers)
        ts.append(time.perf_counter() - t)
        assert r.status_code == 200, (path, r.text[:200])
    ts.sort()
    p95 = ts[int(0.95 * len(ts)) - 1]
    print(f"\n{path}: median {statistics.median(ts) * 1000:.0f} ms, p95 {p95 * 1000:.0f} ms over {RUNS} calls")
    return p95
@pytest.fixture(scope="module")
def hdr(client):
    t = client.post("/api/v1/auth/login", json={"username": "qm", "password": PW}).json()["token"]
    return {"authorization": f"Bearer {t}"}
def test_list_and_detail_p95_under_500_ms(client, hdr):
    assert _p95(client, "/api/v1/incidents", hdr) < 0.5
    items = client.get("/api/v1/incidents", headers=hdr).json()["items"]
    if items:
        assert _p95(client, f"/api/v1/incidents/{items[0]['id']}", hdr) < 0.5
    assert _p95(client, "/api/v1/review-queue", hdr) < 0.5
def test_dashboard_endpoints_p95_under_3_s(client, hdr):
    for path in ("/api/v1/analytics/pareto", "/api/v1/analytics/trends", "/api/v1/analytics/chronic", "/api/v1/kpis"):
        assert _p95(client, path, hdr) < 3.0
