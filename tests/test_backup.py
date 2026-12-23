"""Backup of projects/ with real git, a local bare repository and a fake GitHub."""
import subprocess
from pathlib import Path

import pytest

from qlab.backup import BackupError, PublicRepo, Repo, backup, last_backup, main


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


class FakeHub:
    """A GitHub whose repository is a bare folder on this computer."""

    def __init__(self, remote: Path, private: bool = True, exists: bool = True) -> None:
        self.remote, self.private, self.exists = remote, private, exists
        if exists:
            self.create("x")

    def login(self) -> str:
        return "me"

    def find(self, name: str) -> Repo | None:
        assert name == "me/quantlab-projects"
        return Repo(self.remote.as_posix(), self.private) if self.exists else None

    def create(self, name: str) -> Repo:
        self.remote.mkdir(parents=True, exist_ok=True)
        sh(self.remote, "init", "-q", "--bare")
        sh(self.remote, "symbolic-ref", "HEAD", "refs/heads/main")
        self.exists = True
        return Repo(self.remote.as_posix(), True)


@pytest.fixture(autouse=True)
def plain_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No personal git settings: the backup must bring its own identity."""
    empty = tmp_path / "gitconfig"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def put(root: Path, name: str, text: str) -> Path:
    path = root / "projects" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def on_github(hub: FakeHub) -> set[str]:
    return set(sh(hub.remote, "ls-tree", "-r", "--name-only", "main").split())


def test_first_backup_and_repeat(tmp_path: Path) -> None:
    hub, root = FakeHub(tmp_path / "gh"), tmp_path / "a"
    put(root, "idea/a.py", "x = 1")
    put(root, "_user/watchlist.toml", "[watchlist]")
    put(root, "idea/results/r1/chart.html", "<html>")
    backup(root, hub, lambda line: None)
    assert on_github(hub) == {"idea/a.py", "_user/watchlist.toml"}
    assert last_backup(root)
    before = sh(hub.remote, "rev-parse", "main")
    backup(root, hub, lambda line: None)
    assert sh(hub.remote, "rev-parse", "main") == before


def test_creates_missing_repo_and_refuses_public(tmp_path: Path) -> None:
    root = tmp_path / "a"
    put(root, "idea/a.py", "x")
    backup(root, FakeHub(tmp_path / "new", exists=False), lambda line: None)
    assert (tmp_path / "new" / "HEAD").exists()
    public = FakeHub(tmp_path / "pub", private=False)
    with pytest.raises(PublicRepo):
        backup(root, public, lambda line: None)
    assert sh(public.remote, "for-each-ref") == ""


def test_big_files_are_skipped_with_a_note(tmp_path: Path) -> None:
    hub, root, notes = FakeHub(tmp_path / "gh"), tmp_path / "a", []
    put(root, "idea/big.bin", "x" * 500)
    put(root, "idea/small.py", "x")
    backup(root, hub, notes.append, max_bytes=100)
    assert on_github(hub) == {"idea/small.py"} and "big.bin" in notes[0]


def test_deleted_files_stay_on_github_and_on_disk_only_if_kept(tmp_path: Path) -> None:
    hub, root = FakeHub(tmp_path / "gh"), tmp_path / "a"
    keep, gone = put(root, "idea/keep.py", "1"), put(root, "idea/gone.py", "2")
    backup(root, hub, lambda line: None)
    gone.unlink()
    keep.write_text("changed")
    backup(root, hub, lambda line: None)
    assert "idea/gone.py" in on_github(hub) and not gone.exists()
    assert sh(hub.remote, "show", "main:idea/keep.py") == "changed"


def test_two_computers_keep_both_versions(tmp_path: Path) -> None:
    hub, a, b = FakeHub(tmp_path / "gh"), tmp_path / "a", tmp_path / "b"
    put(a, "idea/notes.md", "A1")
    backup(a, hub, lambda line: None)
    put(b, "idea/notes.md", "B1")  # an older computer with its own work
    put(b, "idea/other.py", "o")
    backup(b, hub, lambda line: None)
    assert (b / "projects/idea/notes.md").read_text() == "B1"
    (conflict,) = (b / "projects/idea").glob("notes.md.conflict-*")
    assert conflict.read_text() == "A1" and (b / "projects/idea/other.py").exists()
    backup(a, hub, lambda line: None)
    assert (a / "projects/idea/other.py").exists() and list((a / "projects/idea").glob("notes.md.conflict-*"))
    put(a, "idea/notes.md", "A2")
    backup(a, hub, lambda line: None)
    put(b, "idea/notes.md", "B2")
    backup(b, hub, lambda line: None)
    texts = {p.read_text() for p in (b / "projects/idea").glob("notes.md*")}
    assert {"B2", "A2", "A1"} <= texts and (b / "projects/idea/notes.md").read_text() == "B2"


def test_new_computer_gets_everything_back(tmp_path: Path) -> None:
    hub, a, c = FakeHub(tmp_path / "gh"), tmp_path / "a", tmp_path / "c"
    put(a, "idea/a.py", "x")
    put(a, "_user/settings.toml", "from_year = 2020")
    backup(a, hub, lambda line: None)
    before = sh(hub.remote, "rev-parse", "main")
    backup(c, hub, lambda line: None)
    assert (c / "projects/_user/settings.toml").read_text() == "from_year = 2020"
    assert (c / "projects/idea/a.py").read_text() == "x" and sh(hub.remote, "rev-parse", "main") == before


def test_another_remote_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "a"
    put(root, "idea/a.py", "x")
    sh(root / "projects", "init", "-q")
    sh(root / "projects", "symbolic-ref", "HEAD", "refs/heads/main")
    sh(root / "projects", "remote", "add", "origin", "https://example.com/other.git")
    with pytest.raises(BackupError, match="another remote"):
        backup(root, FakeHub(tmp_path / "gh"), lambda line: None)


class Offline:
    def login(self) -> str:
        raise BackupError("no internet")


def test_auto_mode_is_quiet_and_never_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "a"
    put(root, "idea/a.py", "x")
    sh(root / "projects", "init", "-q")
    assert main(["--auto"], root, Offline()) == 0 and capsys.readouterr().out == ""
    assert "no internet" in (root / "projects/.git/ql_backup.log").read_text()
    assert main([], root, Offline()) == 1 and "no internet" in capsys.readouterr().out
    assert main(["--auto"], root, FakeHub(tmp_path / "pub", private=False)) == 0
    assert "PUBLIC" in capsys.readouterr().out
    put(root, "_user/settings.toml", "auto_backup = false")
    assert main(["--auto"], root, None) == 0
