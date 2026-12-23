"""Manager: backup status and backup now."""
import pytest
from test_backup import FakeHub, plain_git  # noqa: F401  (fixture)
from test_datahub_engine import world  # noqa: F401  (fixture)
from test_manager import call, manager  # noqa: F401  (fixture)

import qlab.manager.backup_api as backup_api
from qlab.manager.server import ManagerServer


def test_backup_now(manager: ManagerServer, tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    hub = FakeHub(tmp_path / "gh")
    monkeypatch.setattr(backup_api, "HUB", lambda: hub)
    (manager.app.root / "projects").mkdir()
    (manager.app.root / "projects" / "a.txt").write_text("x")
    assert call(manager, "/api/backup")[1] == {"last": None, "auto": True}
    status, body = call(manager, "/api/backup", {})
    assert status == 200 and "Backup done" in body["lines"][-1]
    assert call(manager, "/api/backup")[1]["last"] == body["last"]
    hub.private = False
    assert call(manager, "/api/backup", {})[0] == 400
