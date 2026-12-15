from __future__ import annotations

from decimal import Decimal

import pytest

from elevsim.contract import ContractError, format_ms, parse_ms, seconds_to_ms


@pytest.mark.parametrize(
    ("text", "ms"),
    [("0", 0), ("3.10", 3100), ("9.85", 9850), ("22.217", 22217), ("1e1", 10000), (" 2.5 ", 2500)],
)
def test_parse_ms_exact(text: str, ms: int) -> None:
    assert parse_ms(text) == ms


def test_parse_ms_rounds_half_up_and_warns() -> None:
    with pytest.warns(UserWarning, match="finer than 1 ms"):
        assert parse_ms("0.0005") == 1
    with pytest.warns(UserWarning):
        assert parse_ms("1.2344") == 1234


@pytest.mark.parametrize("bad", ["abc", "-1", "nan", "inf", ""])
def test_parse_ms_rejects(bad: str) -> None:
    with pytest.raises(ContractError):
        parse_ms(bad)


@pytest.mark.parametrize(
    ("ms", "text"), [(0, "0.000"), (3100, "3.100"), (22217, "22.217"), (5, "0.005")]
)
def test_format_ms(ms: int, text: str) -> None:
    assert format_ms(ms) == text
    assert parse_ms(text) == ms


def test_format_ms_rejects_negative() -> None:
    with pytest.raises(ValueError):
        format_ms(-1)


def test_seconds_to_ms_from_json_decimal() -> None:
    assert seconds_to_ms(Decimal("2.5")) == 2500
    assert seconds_to_ms(2) == 2000
