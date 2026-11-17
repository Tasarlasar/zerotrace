import pytest

from zerotrace.ingestion.normalise import (
    normalise_batch_code,
    normalise_product_ref,
    parse_datetime,
)


@pytest.mark.parametrize("raw", ["B-0401", "b401", " B 401 ", "B401.", "Batch B401", "b/0401"])
def test_batch_variants_map_to_b401(raw):
    assert normalise_batch_code(raw) == "B401"


def test_batch_blank_is_none_and_not_imputed():
    assert normalise_batch_code("") is None
    assert normalise_batch_code("   ") is None
    assert normalise_batch_code(None) is None


@pytest.mark.parametrize(("raw", "want"), [("Product X", "X"), (" x ", "X"), ("P-007", "P007"),
                                           ("p007", "P007"), ("PRODUCT-P007", "P007")])
def test_product_ref(raw, want):
    assert normalise_product_ref(raw) == want


def test_parse_datetime_formats_and_no_guessing():
    assert parse_datetime("2012-03-04 10:15").day == 4
    assert parse_datetime("04-Mar-2012 10:15").month == 3
    assert parse_datetime("2012/03/04 10:15").year == 2012
    assert parse_datetime("04/03/2012") is None  # ambiguous day/month order is never guessed
    assert parse_datetime("") is None
