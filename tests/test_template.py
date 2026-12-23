"""The project template exists and its scripts are valid Python that use Project()."""
import ast

import pytest

from qlab.paths import workspace_root

TEMPLATE = workspace_root() / "templates" / "project"
SCRIPTS = ("01_explore.py", "02_backtest.py", "03_robustness.py")


@pytest.mark.parametrize("name", SCRIPTS)
def test_script_parses_and_uses_project(name: str) -> None:
    text = (TEMPLATE / name).read_text(encoding="utf-8")
    ast.parse(text)
    assert "Project()" in text and "# %%" in text


def test_template_docs_exist() -> None:
    assert (TEMPLATE / "notes.md").is_file() and (TEMPLATE / "README.md").is_file()
