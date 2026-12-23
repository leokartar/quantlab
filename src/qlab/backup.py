"""Back up projects/ to a private GitHub repository. Nothing is ever deleted on either side."""
from __future__ import annotations

import re
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from qlab.datahub.catalog import user_dir
from qlab.datahub.settings import read_toml
from qlab.paths import workspace_root

REPO_NAME = "quantlab-projects"
BRANCH = "main"
MAX_FILE_BYTES = 50 * 1024 * 1024
TIMEOUT_S = 180
LAST_FILE = "ql_last_backup"  # inside .git, so it is not backed up itself
LOG_FILE = "ql_backup.log"
IGNORE = ("__pycache__/", "*.pyc", ".ipynb_checkpoints/", ".venv/", "**/results/**/*.html")  # charts can be rebuilt
IDENTITY = (("user.name", "QuantLab"), ("user.email", "quantlab@localhost"))


class BackupError(ValueError):
    """The backup could not be completed."""


class PublicRepo(BackupError):
    """The backup repository is public, so nothing is uploaded."""


@dataclass(frozen=True)
class Repo:
    url: str
    private: bool


class Hub(Protocol):
    def login(self) -> str: ...
    def find(self, name: str) -> Repo | None: ...
    def create(self, name: str) -> Repo: ...


class GitHubCli:
    """GitHub through the `gh` command (already signed in by the installer)."""

    def _gh(self, *args: str) -> str:
        try:
            done = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8",
                                  stdin=subprocess.DEVNULL, timeout=TIMEOUT_S)
        except FileNotFoundError as error:
            raise BackupError("GitHub CLI (gh) is not installed. Run install.sh again.") from error
        except subprocess.TimeoutExpired as error:
            raise BackupError("GitHub did not answer in time") from error
        if done.returncode != 0:
            raise BackupError(done.stderr.strip() or "gh failed")
        return done.stdout.strip()

    def login(self) -> str:
        return self._gh("api", "user", "--jq", ".login")

    def find(self, name: str) -> Repo | None:
        try:
            out = self._gh("repo", "view", name, "--json", "url,isPrivate", "--jq", '.url + " " + (.isPrivate|tostring)')
        except BackupError as error:
            if "could not resolve" in str(error).lower() or "not found" in str(error).lower():
                return None
            raise
        url, private = out.split()
        return Repo(url, private == "true")

    def create(self, name: str) -> Repo:
        self._gh("repo", "create", name, "--private")
        found = self.find(f"{self.login()}/{name}")
        if found is None:
            raise BackupError(f"Could not create {name}")
        return found


def git(folder: Path, *args: str, stdin: str | None = None, check: bool = True,
        binary: bool = False) -> subprocess.CompletedProcess:
    """Run git in `folder`. Paths are literal, and git never asks for input."""
    kwargs = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
    if not binary:
        kwargs |= {"text": True, "encoding": "utf-8", "errors": "replace"}
    env = {**__import__("os").environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        done = subprocess.run(["git", "-c", "core.quotepath=false", "--literal-pathspecs", *args],
                              cwd=folder, capture_output=True, timeout=TIMEOUT_S, env=env, **kwargs)
    except subprocess.TimeoutExpired as error:
        raise BackupError(f"git {args[0]} took too long") from error
    if check and done.returncode != 0:
        message = done.stderr if binary else done.stderr or done.stdout
        raise BackupError(f"git {args[0]} failed: {message.strip() if not binary else message.decode(errors='replace')}")
    return done


def ensure_repo(folder: Path) -> None:
    """Make projects/ a git repository on the main branch."""
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / ".git").exists():
        git(folder, "init", "-q")
        git(folder, "symbolic-ref", "HEAD", f"refs/heads/{BRANCH}")
    if git(folder, "symbolic-ref", "--short", "HEAD").stdout.strip() != BRANCH:
        raise BackupError(f"projects/ is on another branch than {BRANCH}")
    for key, value in IDENTITY:
        if git(folder, "config", "--get", key, check=False).returncode != 0:
            git(folder, "config", key, value)
    exclude = folder / ".git" / "info" / "exclude"  # per computer, so it never shows up on GitHub
    exclude.parent.mkdir(exist_ok=True)
    known = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
    missing = [pattern for pattern in IGNORE if pattern not in known]
    if missing:
        with exclude.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write("\n" + "\n".join(missing) + "\n")


def set_remote(folder: Path, url: str) -> None:
    current = git(folder, "remote", "get-url", "origin", check=False)
    if current.returncode != 0:
        git(folder, "remote", "add", "origin", url)
        return
    same = [u.strip().lower().removesuffix(".git") for u in (current.stdout, url)]
    if same[0] != same[1]:
        raise BackupError(f"projects/ already uses another remote: {current.stdout.strip()}")


def commit_all(folder: Path, host: str, stamp: str, max_bytes: int) -> list[str]:
    """Commit new and changed files. Deleted files are not recorded; big files are skipped."""
    listing = git(folder, "ls-files", "-z", "--others", "--modified", "--exclude-standard").stdout
    wanted: list[str] = []
    skipped: list[str] = []
    for name in filter(None, listing.split("\0")):
        path = folder / name
        if path.is_file():
            (skipped if path.stat().st_size > max_bytes else wanted).append(name)
    if wanted:
        git(folder, "add", "--ignore-removal", "--pathspec-from-file=-", "--pathspec-file-nul", stdin="\0".join(wanted))
    if git(folder, "diff", "--cached", "--quiet", check=False).returncode != 0:
        git(folder, "commit", "-q", "-m", f"Backup {host} {stamp}")
    return skipped


def _blob(folder: Path, stage: int, name: str) -> bytes | None:
    done = git(folder, "show", f":{stage}:{name}", check=False, binary=True)
    return done.stdout if done.returncode == 0 else None


def keep_both(folder: Path, name: str, host: str, stamp: str) -> None:
    """Resolve one conflict: this computer's file stays, the other version is saved beside it."""
    ours, theirs = _blob(folder, 2, name), _blob(folder, 3, name)
    if theirs is None:
        git(folder, "add", "--", name)
    elif ours is None:
        git(folder, "checkout", "--theirs", "--", name)
        git(folder, "add", "--", name)
    else:
        other, count = f"{name}.conflict-{host}-{stamp}", 1
        while (folder / other).exists():  # never overwrite an earlier saved version
            count += 1
            other = f"{name}.conflict-{host}-{stamp}-{count}"
        (folder / other).write_bytes(theirs)
        git(folder, "checkout", "--ours", "--", name)
        git(folder, "add", "--", name, other)


def merge_remote(folder: Path, host: str, stamp: str) -> None:
    done = git(folder, "merge", "-q", "--no-edit", "--allow-unrelated-histories", f"origin/{BRANCH}", check=False)
    if done.returncode == 0:
        return
    conflicted = [n for n in git(folder, "diff", "--name-only", "--diff-filter=U", "-z").stdout.split("\0") if n]
    if not conflicted:
        git(folder, "merge", "--abort", check=False)
        raise BackupError(f"Could not combine with GitHub: {(done.stderr or done.stdout).strip()}")
    for name in conflicted:
        keep_both(folder, name, host, stamp)
    git(folder, "commit", "-q", "--no-edit")


def _remote_has_branch(folder: Path) -> bool:
    git(folder, "fetch", "-q", "origin")
    return git(folder, "rev-parse", "--verify", "-q", f"origin/{BRANCH}", check=False).returncode == 0


def backup(root: Path, hub: Hub, log: Callable[[str], None] = print, max_bytes: int = MAX_FILE_BYTES) -> None:
    """Save projects/ to the private repository, merging with what is already there."""
    folder = root / "projects"
    host = re.sub(r"[^A-Za-z0-9_-]", "-", socket.gethostname())
    stamp = time.strftime("%Y%m%d-%H%M%S")
    account = hub.login()
    repo = hub.find(f"{account}/{REPO_NAME}") or hub.create(REPO_NAME)
    if not repo.private:
        raise PublicRepo(f"{account}/{REPO_NAME} is PUBLIC, so nothing was uploaded. "
                         "Make it private on GitHub (Settings, Danger Zone), then run the backup again.")
    ensure_repo(folder)
    set_remote(folder, repo.url)
    for name in commit_all(folder, host, stamp, max_bytes):
        log(f"NOTE: skipped {name} (larger than {max_bytes // (1024 * 1024)} MB)")
    for attempt in (1, 2):
        if _remote_has_branch(folder):
            merge_remote(folder, host, stamp)
        pushed = git(folder, "push", "-q", "-u", "origin", f"HEAD:{BRANCH}", check=False)
        if pushed.returncode == 0:
            break
        if attempt == 2:
            raise BackupError(f"Upload failed: {pushed.stderr.strip()}")
    (folder / ".git" / LAST_FILE).write_text(time.strftime("%Y-%m-%dT%H:%M:%S"), encoding="utf-8")
    log(f"Backup done: {account}/{REPO_NAME} (private)")


def last_backup(root: Path) -> str | None:
    marker = root / "projects" / ".git" / LAST_FILE
    return marker.read_text(encoding="utf-8") if marker.is_file() else None


def main(argv: Sequence[str] | None = None, root: Path | None = None, hub: Hub | None = None) -> int:
    """`--auto` is quiet and never fails: offline or any problem is written to a log file."""
    auto = "--auto" in (argv if argv is not None else sys.argv[1:])
    home = root or workspace_root()
    if auto and read_toml(user_dir(home) / "settings.toml").get("auto_backup", True) is False:
        return 0
    say: Callable[[str], None] = (lambda line: print(line) if line.startswith("NOTE") else None) if auto else print
    try:
        backup(home, hub or GitHubCli(), say)
    except PublicRepo as error:
        print(f"NOTE: {error}")
        return 0 if auto else 1
    except BackupError as error:
        if not auto:
            print(f"ERROR: {error}")
            return 1
        log = home / "projects" / ".git" / LOG_FILE
        if log.parent.is_dir():
            with log.open("a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {error}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
