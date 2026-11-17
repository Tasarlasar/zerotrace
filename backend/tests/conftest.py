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
