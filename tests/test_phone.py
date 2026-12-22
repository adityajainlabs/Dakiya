import pytest

from app.utils import normalize_phone


@pytest.mark.parametrize("raw", [
    "9876543210",
    "09876543210",
    "919876543210",
    "+919876543210",
    "+91 98765-43210",
    "(+91) 98765 43210",
])
def test_indian_formats_become_one_format(raw):
    assert normalize_phone(raw) == "919876543210"


@pytest.mark.parametrize("raw", [None, "", "abc", "+-  "])
def test_no_digits_gives_none(raw):
    assert normalize_phone(raw) is None


def test_foreign_number_is_not_turned_into_an_indian_one():
    assert normalize_phone("+44 7911 123456") == "447911123456"
