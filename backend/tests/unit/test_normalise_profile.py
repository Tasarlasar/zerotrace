from datetime import datetime

import pytest

from zerotrace.ingestion.normalise import parse_datetime_profile, split_serials


def test_iso_always_works_and_slashed_needs_declared_order():
    assert parse_datetime_profile("2024-03-04", "iso") == datetime(2024, 3, 4)
    assert parse_datetime_profile("04/03/2024", "iso") is None  # never guessed
    assert parse_datetime_profile("04/03/2024", "dmy") == datetime(2024, 3, 4)
    assert parse_datetime_profile("04/03/2024", "mdy") == datetime(2024, 4, 3)
    assert parse_datetime_profile("13/03/2024 10:30", "dmy") == datetime(2024, 3, 13, 10, 30)
    assert parse_datetime_profile("13/03/2024", "mdy") is None  # month 13 is invalid, not swapped


def test_excel_serial():
    assert parse_datetime_profile("45000", "excel") == datetime(2023, 3, 15)
    assert parse_datetime_profile("45000.5", "excel") == datetime(2023, 3, 15, 12)
    assert parse_datetime_profile("45000", "iso") is None
    assert parse_datetime_profile("-3", "excel") is None


def test_unparseable_is_none_not_default():
    for raw in ("", "   ", None, "not a date", "2024-13-45"):
        assert parse_datetime_profile(raw, "iso") is None


def test_unknown_order_rejected():
    with pytest.raises(ValueError):
        parse_datetime_profile("2024-01-01", "ymd")


def test_split_serials():
    assert split_serials("Z-004412") == [4412]
    assert split_serials("4590") == [4590]
    assert split_serials("") == [] and split_serials(None) == []
