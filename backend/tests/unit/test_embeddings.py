import numpy as np
import pytest

from zerotrace.nlp.embeddings import TfidfSvdProvider, build_provider, try_bge
from zerotrace.nlp.vector_index import VectorIndex

CORPUS = ["Found a hair in the pack", "Small plastic piece inside the product", "Seal torn on arrival",
          "Carton crushed and leaking", "Product tastes bitter", "Strange smell on opening",
          "Cap loose and leaked", "Label peeling off the pack", "Black speck in the product",
          "Weevils found in the bag"] * 8


def test_provider_is_deterministic_normalised_and_versioned():
    a = TfidfSvdProvider(dim=16).fit(CORPUS)
    b = TfidfSvdProvider(dim=16).fit(CORPUS)
    va, vb = a.embed(["Seal torn on arrival"]), b.embed(["Seal torn on arrival"])
    assert np.allclose(va, vb) and a.version == b.version
    assert abs(np.linalg.norm(va[0]) - 1) < 1e-5
    sim_close = float(a.embed(["Seal was torn"])[0] @ va[0])
    sim_far = float(a.embed(["Weevils in the bag"])[0] @ va[0])
    assert sim_close > sim_far


def test_save_load_roundtrip(tmp_path):
    a = TfidfSvdProvider(dim=16).fit(CORPUS)
    path = a.save(tmp_path)
    b = TfidfSvdProvider.load(path)
    assert b.version == a.version
    assert np.allclose(a.embed(["x y z"]), b.embed(["x y z"]))


def test_bge_request_falls_back_offline():
    pytest.importorskip  # noqa: B018
    prov, reason = try_bge()
    if prov is not None:
        pytest.skip("bge model is available locally; fallback path not exercised")
    chosen = build_provider(CORPUS, prefer="bge")
    assert isinstance(chosen, TfidfSvdProvider)
    assert chosen.fallback_reason and "bge unavailable" in chosen.fallback_reason
    assert reason


def test_vector_index_top_k_and_filters():
    from datetime import datetime, timedelta
    prov = TfidfSvdProvider(dim=16).fit(CORPUS)
    vecs = prov.embed(CORPUS[:10])
    idx = VectorIndex(prov.dim, prov.version)
    t0 = datetime(2024, 1, 1)
    for i, v in enumerate(vecs):
        idx.add(f"c{i}", t0 + timedelta(days=i), v)
    hits = idx.top_k(vecs[2], k=3)
    assert hits[0][0] == "c2" and hits[0][1] > 0.99
    assert idx.top_k(vecs[2], k=3, exclude="c2")[0][0] != "c2"
    early = idx.top_k(vecs[2], k=10, received_before=t0 + timedelta(days=4))
    assert {h[0] for h in early} <= {f"c{i}" for i in range(5)}
    far = idx.top_k(vecs[2], k=10, exclude_within=(t0 + timedelta(days=2), timedelta(days=1)))
    assert not {h[0] for h in far} & {"c1", "c2", "c3"}
    assert idx.top_k(vecs[0], k=3) == idx.top_k(vecs[0], k=3)


@pytest.mark.slow
def test_top10_similar_under_500ms_on_25000_records():
    import time
    from datetime import datetime
    rng = np.random.default_rng(0)
    vecs = rng.normal(size=(25000, 128)).astype(np.float32)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
    idx = VectorIndex(128, "bench")
    idx.ids = [f"c{i}" for i in range(25000)]
    idx.times = [datetime(2020, 1, 1)] * 25000
    idx.matrix = vecs
    idx._pos = {c: i for i, c in enumerate(idx.ids)}
    times = []
    for i in range(50):
        t = time.perf_counter()
        hits = idx.top_k(vecs[i], k=10, exclude=f"c{i}", received_before=datetime(2021, 1, 1))
        times.append(time.perf_counter() - t)
    assert len(hits) == 10
    assert float(np.percentile(times, 95)) < 0.5
