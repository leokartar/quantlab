"""Download (resume, retry, damaged file) and conversion, on a local fake server."""
import gzip
import subprocess
import sys
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import polars as pl
import pytest

from qlab.datahub.convert import COLUMNS, build, replace_years, write_parquet
from qlab.datahub.download import Job, download, download_all
from qlab.paths import workspace_root

HEADER = "timestamp,open,high,low,close,volume\n"
BODY = gzip.compress((HEADER + "1,1,1,1,1,1\n" * 50).encode())
FRIDAY_1659_NY = 1677880740000  # 2023-03-03 21:59 UTC
FRIDAY_1700_NY = FRIDAY_1659_NY + 60_000


class Fake(BaseHTTPRequestHandler):
    """Serves BODY with Range support; `plan` injects one failure per request."""

    plan: list[str] = []
    ranges: list[str] = []

    def do_GET(self) -> None:
        action = self.plan.pop(0) if self.plan else "ok"
        if action == "500":
            self.send_error(500)
            return
        wanted = self.headers.get("Range", "")
        self.ranges.append(wanted)
        start = int(wanted[6:-1]) if wanted else 0
        body = b"not gzip" if action == "bad" else BODY[start:]
        self.send_response(206 if wanted else 200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body[: len(body) // 2] if action == "cut" else body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture()
def url(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("no_proxy", "*")
    Fake.plan, Fake.ranges = [], []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/x.csv.gz"
    httpd.shutdown()
    httpd.server_close()


def test_download_then_cache(url: str, tmp_path: Path) -> None:
    job = Job(url, tmp_path / "a" / "x.csv.gz", len(BODY))
    assert download_all([job], delay=0)[0].read_bytes() == BODY
    download(job, delay=0)
    assert len(Fake.ranges) == 1


@pytest.mark.parametrize("failure", ["500", "cut", "bad"])
def test_download_retries(url: str, tmp_path: Path, failure: str) -> None:
    Fake.plan = [failure]
    got = download(Job(url, tmp_path / "x.csv.gz", len(BODY)), delay=0)
    assert got.read_bytes() == BODY and not list(tmp_path.glob("*.part"))


def test_download_resumes_part_file(url: str, tmp_path: Path) -> None:
    (tmp_path / "x.csv.gz.part").write_bytes(BODY[:10])
    assert download(Job(url, tmp_path / "x.csv.gz", len(BODY)), delay=0).read_bytes() == BODY
    assert Fake.ranges == ["bytes=10-"]


def test_download_gives_up_on_damaged_file(url: str, tmp_path: Path) -> None:
    Fake.plan = ["bad"] * 2
    with pytest.raises(OSError, match="Damaged"):
        download(Job(url, tmp_path / "x.csv.gz", len(BODY)), attempts=2, delay=0)
    assert not list(tmp_path.iterdir())


def _csv(folder: Path, side: str, rows: list[str], name: str = "T") -> Path:
    path = folder / f"{name}_2023_{side}.csv.gz"
    path.write_bytes(gzip.compress((HEADER + "".join(r + "\n" for r in rows)).encode()))
    return path


def _sample(folder: Path) -> tuple[Path, Path]:
    a, b = FRIDAY_1659_NY, FRIDAY_1700_NY
    bid = _csv(folder, "bid", [f"{b},5,6,4,5,1", f"{a},5489,5490,5488,5489,1", f"{a},1,1,1,1,1"])
    ask = _csv(folder, "ask", [f"{a},5490.5,5491,5489,5490,2"])
    return bid, ask


def test_build_and_write(tmp_path: Path) -> None:
    bid, ask = _sample(tmp_path)
    df, report = build([bid], [ask])
    assert df.columns == COLUMNS and df["session_date"].to_list() == [date(2023, 3, 3), date(2023, 3, 4)]
    assert (report.rows, report.dups_removed, report.only_in_bid, report.only_in_ask) == (2, 1, 1, 0)
    assert report.first_utc == "2023-03-03 21:59" and df["ask_close"].to_list() == [5490.0, None]
    target = tmp_path / "out" / "T.parquet"
    write_parquet(df, target)
    assert pl.read_parquet(target).equals(df) and list(target.parent.iterdir()) == [target]
    with pytest.raises(ValueError):
        write_parquet(pl.concat([df, df]), target)
    assert pl.read_parquet(target).equals(df)


def test_replace_years_touches_only_that_year(tmp_path: Path) -> None:
    df, _ = build(*[[p] for p in _sample(tmp_path)])
    older = df.head(1).with_columns(pl.col("ts_utc").dt.offset_by("-1y"))
    merged = replace_years(pl.concat([older, df]), df.head(1), [2023])
    assert merged.equals(pl.concat([older, df.head(1)]))


def test_tool_converts_a_tree(tmp_path: Path) -> None:
    folder = tmp_path / "FOREX" / "T"
    folder.mkdir(parents=True)
    _sample(folder)
    tool = str(workspace_root() / "tools" / "convert_to_parquet.py")
    done = subprocess.run([sys.executable, tool, str(tmp_path)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert pl.read_parquet(tmp_path / "parquet" / "FOREX" / "T.parquet").height == 2
