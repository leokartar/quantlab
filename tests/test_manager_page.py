"""The manager screen is one self-contained file."""
import re

from qlab.manager.server import PAGE


def test_page_has_no_external_resources() -> None:
    text = PAGE.read_text(encoding="utf-8")
    assert not re.search(r"https?://", text) and "<link" not in text and "<script src" not in text


def test_page_never_inserts_raw_html() -> None:
    text = PAGE.read_text(encoding="utf-8")
    assert "innerHTML" not in text and "insertAdjacentHTML" not in text
