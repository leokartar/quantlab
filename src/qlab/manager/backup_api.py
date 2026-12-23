"""Manager endpoints for the backup of projects/."""
from __future__ import annotations

import threading
from collections.abc import Callable

from qlab.backup import GitHubCli, backup, last_backup
from qlab.datahub.catalog import user_dir
from qlab.datahub.settings import read_toml
from qlab.manager.api import App, Busy

HUB = GitHubCli  # tests replace this with a fake
_running = threading.Lock()


def status(app: App, body: dict) -> dict:
    saved = read_toml(user_dir(app.root) / "settings.toml")
    return {"last": last_backup(app.root), "auto": saved.get("auto_backup", True)}


def backup_now(app: App, body: dict) -> dict:
    if not _running.acquire(blocking=False):
        raise Busy("A backup is already running")
    try:
        lines: list[str] = []
        backup(app.root, HUB(), lines.append)
        return {"lines": lines, "last": last_backup(app.root)}
    finally:
        _running.release()


ROUTES: dict[tuple[str, str], Callable[[App, dict], dict]] = {
    ("GET", "/api/backup"): status,
    ("POST", "/api/backup"): backup_now,
}
