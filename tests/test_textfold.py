import pytest

from freefall.textfold import fold


@pytest.mark.parametrize(("text", "expected"), [
    ("Café", "Cafe"),
    ("señal", "senal"),
    ("Ångström", "Angstrom"),
    ("日本", "日本"),
    ("", ""),
])
def test_fold_drops_accents_and_keeps_the_rest(text, expected):
    assert fold(text) == expected
