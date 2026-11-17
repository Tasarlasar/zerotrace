import pytest

from zerotrace.db import init_db, make_engine
from zerotrace.synth.generator import Params, generate


@pytest.fixture()
def engine(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    init_db(eng)
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def synth_dir(tmp_path_factory):
    """Small (1,500 complaints) synthetic dataset, generated once per test session."""
    out = tmp_path_factory.mktemp("synth")
    generate(out, Params.small(1500))
    return out


# ----------------------------------------------------------------- pipeline environment (G2)
import json  # noqa: E402
import shutil  # noqa: E402

from sqlalchemy.orm import Session  # noqa: E402


@pytest.fixture(scope="session")
def pipeline_base(tmp_path_factory, synth_dir):
    """Seeded small database with embeddings, labels and trained models (no scenario complaints
    replayed). Built once; tests copy it so replays never leak between modules."""
    from zerotrace.nlp.pipeline import build_models, classify_all
    from zerotrace.synth.loader import seed

    d = tmp_path_factory.mktemp("pipeline")
    db = d / "base.db"
    eng = make_engine(f"sqlite:///{db}")
    seed(eng, "all", reset=True, directory=synth_dir)
    with Session(eng) as s:
        m, report = build_models(s, d / "models", save=True, synth_dir=synth_dir)
        classify_all(s, m)
        s.commit()
    eng.dispose()
    return {"db": db, "models": d / "models", "synth": synth_dir, "report": report, "dir": d}


def replay_rows(synth_dir, tag):
    rows = json.loads((synth_dir / f"{tag}_replay.json").read_text())
    return sorted(rows, key=lambda r: (r["received_at"], r["source_id"]))


@pytest.fixture()
def env(pipeline_base, tmp_path):
    """Fresh copy of the base database plus loaded models. Yields (session, models, helpers)."""
    from zerotrace.nlp.pipeline import load_models

    db = tmp_path / "copy.db"
    shutil.copy(pipeline_base["db"], db)
    eng = make_engine(f"sqlite:///{db}")
    with Session(eng) as s:
        m = load_models(s, pipeline_base["models"])
        yield s, m, pipeline_base["synth"]
    eng.dispose()
