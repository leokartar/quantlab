"""Manager API on a random port, over the fake release tree."""
import json
import threading
import time
import urllib.error
import urllib.request
from collections import Counter

import pytest
from test_datahub_engine import MARKETS, world  # noqa: F401  (fixture)

from qlab.manager.api import App
from qlab.manager.queue import Cancelled, Item, ItemMonitor
from qlab.manager.server import ManagerServer


@pytest.fixture()
def manager(world):  # noqa: F811
    server = ManagerServer(App(world[0]))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.app.queue.cancel()
    server.shutdown()
    server.server_close()


def call(server: ManagerServer, path: str, body: dict | None = None, token: str | None = None,
         host: str | None = None) -> tuple[int, dict]:
    headers = {"X-QL-Token": server.token if token is None else token}
    if host:
        headers["Host"] = host
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}{path}",
        data=None if body is None else json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def wait_idle(server: ManagerServer) -> dict:
    deadline = time.monotonic() + 30
    while server.app.queue.busy():
        assert time.monotonic() < deadline, server.app.queue.snapshot()
        time.sleep(0.05)
    return call(server, "/api/queue")[1]


def test_security(manager: ManagerServer) -> None:
    assert call(manager, "/api/queue", token="")[0] == 401
    assert call(manager, "/api/queue", token="wrong")[0] == 401
    assert call(manager, "/api/queue", host="evil.example")[0] == 403
    assert call(manager, "/api/../../pyproject.toml")[0] == 404
    assert call(manager, "/", token="")[0] == 401
    with urllib.request.urlopen(manager.url, timeout=10) as response:
        assert b"QuantLab" in response.read()


def test_install_list_and_delete(manager: ManagerServer) -> None:
    assert {m["status"] for m in call(manager, "/api/markets")[1]["markets"]} == {"not installed"}
    assert call(manager, "/api/presets")[1]["watchlist"] == list(MARKETS)
    size = call(manager, "/api/estimate", {"keys": ["EURUSD"]})[1]
    assert size["fits"] and size["download_bytes"] > 0
    assert call(manager, "/api/queue", {"keys": ["EURUSD"], "action": "sync"})[0] == 200
    item = wait_idle(manager)["items"][0]
    assert (item["status"], item["years_done"], item["years_total"]) == ("done", 2, 2), item
    assert item["bytes_done"] == item["bytes_total"] == size["download_bytes"]
    asset = call(manager, "/api/installed")[1]["assets"][0]
    assert (asset["name"], asset["rows"], asset["first"], asset["managed"]) == ("EURUSD", 2, "2022-03-01", True)
    assert call(manager, "/api/delete", {"names": ["EURUSD"]})[0] == 400
    assert call(manager, "/api/delete", {"names": ["../x"], "confirm": True})[0] == 400
    assert call(manager, "/api/delete", {"names": ["EURUSD"], "confirm": True})[0] == 200
    assert call(manager, "/api/installed")[1]["assets"] == []


def test_pause_cancel_retry_and_busy(manager: ManagerServer) -> None:
    call(manager, "/api/queue/pause", {})
    call(manager, "/api/queue", {"keys": ["EURUSD", "GBPUSD"], "action": "sync"})
    assert call(manager, "/api/delete", {"names": ["EURUSD"], "confirm": True})[0] == 409
    state = call(manager, "/api/queue/cancel", {"key": "GBPUSD"})[1]
    assert [i["status"] for i in state["items"]] == ["queued", "cancelled"]
    call(manager, "/api/queue/resume", {})
    wait_idle(manager)
    call(manager, "/api/queue/retry", {})
    assert [i["status"] for i in wait_idle(manager)["items"]] == ["done", "done"]


def test_bad_requests(manager: ManagerServer) -> None:
    for body in ({"keys": []}, {"keys": ["NOPE"]}, {"keys": [["x"]]}, {"keys": ["EURUSD"], "from_year": "2020"}):
        assert call(manager, "/api/estimate", body)[0] == 400
    assert call(manager, "/api/queue", {"keys": ["EURUSD"], "action": "x"})[0] == 400


def test_cancel_stops_a_running_download() -> None:
    running = threading.Event()
    running.set()
    item = Item(None, False, None, cancel=True)
    with pytest.raises(Cancelled):
        ItemMonitor(item, running, Counter()).advance(1)
