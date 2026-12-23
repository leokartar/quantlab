"""Environment sanity tests."""
from zoneinfo import ZoneInfo

import qlab


def test_version() -> None:
    assert qlab.__version__


def test_tzdata_available() -> None:
    assert ZoneInfo("America/New_York").key == "America/New_York"
