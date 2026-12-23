"""The docs name every command and flag that exists."""
import re

from qlab.paths import workspace_root

ROOT = workspace_root()


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_install_flags_are_documented() -> None:
    parser = re.search(r"parse_args\(\) \{.*?\n\}\n", read("install.sh"), re.S).group(0)
    flags = set(re.findall(r"--[a-z-]+", parser))
    assert {"--dir", "--all", "--markets", "--from-year", "--no-data", "--keep-raw", "--no-vscode", "--no-gh", "--yes"} <= flags
    missing = [f for f in flags if f"`{f}" not in read("README.md")]
    assert not missing, missing


def test_ql_commands_are_documented() -> None:
    usage = re.search(r'USAGE="Usage: bash ql.sh (.*?)"', read("ql.sh")).group(1)
    commands = {part.split()[0] for part in usage.split("|")}
    readme = read("README.md")
    assert commands >= {"new", "sync", "test", "check", "run", "manager", "update", "backup", "data"}
    assert [c for c in commands if f"bash ql.sh {c}" not in readme] == []


def test_guide_has_every_platform_and_the_install_line() -> None:
    guide = read("GUIDE.md")
    line = "curl -fsSL https://raw.githubusercontent.com/leokartar/quantlab/main/install.sh | bash"
    assert line in guide and line in read("README.md")
    for heading in ("### Windows", "### macOS", "### Linux", "## 5. Update", "## 6. Backup", "## 7. New computer", "## 8. Troubleshooting"):
        assert heading in guide
