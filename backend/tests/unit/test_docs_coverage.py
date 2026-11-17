"""docs/FR_COVERAGE.md lists every TRD functional requirement exactly once."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TRD = ROOT.parent / "ZeroTrace_TRD.md"


def _doc_ids():
    text = (ROOT / "docs" / "FR_COVERAGE.md").read_text()
    return re.findall(r"^\| (FR-\d{3}) \|", text, flags=re.M)


def test_every_trd_fr_appears_exactly_once_in_the_coverage_table():
    ids = _doc_ids()
    assert len(ids) == len(set(ids)), "an FR is listed twice"
    if TRD.exists():                      # the TRD sits next to the repository, not inside it
        trd = set(re.findall(r"^\| (FR-\d{3}) \|", TRD.read_text(), flags=re.M))
        assert len(trd) == 77
        assert set(ids) == trd
    else:
        assert len(ids) == 77


def test_every_row_has_a_known_status():
    text = (ROOT / "docs" / "FR_COVERAGE.md").read_text()
    for line in text.splitlines():
        if re.match(r"^\| FR-\d{3} \|", line):
            assert line.split("|")[3].strip() in {"Implemented", "Partial", "Deferred"}, line
