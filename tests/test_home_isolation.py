"""A test's data folder is its own, never the real ~/.freefall (see conftest.py)."""

from pathlib import Path

from freefall.config import Config


def test_data_folder_is_not_the_real_one(own_home, real_home):
    data = Path(Config().data_dir)
    assert data == own_home / ".freefall"
    assert Path.home() == own_home
    assert real_home not in data.parents
