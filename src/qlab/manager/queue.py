"""One background worker that installs markets, with progress, pause, cancel and retry."""
from __future__ import annotations

import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from qlab.datahub.catalog import Market
from qlab.datahub.download import Job, Monitor
from qlab.datahub.engine import Context, Options, check_space, install, plan
from qlab.datahub.generated import refresh

LOG_LINES = 500
PAUSE_POLL_S = 0.2
ACTIVE = ("downloading", "converting")
BUSY = ("queued", *ACTIVE)


class Cancelled(Exception):
    """The user stopped this market; partial downloads stay for later."""


@dataclass
class Item:
    market: Market
    rebuild: bool
    from_year: int | None
    status: str = "queued"
    message: str = ""
    bytes_done: int = 0
    bytes_total: int = 0
    years_done: int = 0
    years_total: int = 0
    seconds: float = 0.0  # time spent downloading, pauses excluded
    cancel: bool = False

    def view(self) -> dict[str, object]:
        speed = self.bytes_done / self.seconds if self.seconds else 0.0
        left = max(self.bytes_total - self.bytes_done, 0)
        return {
            "key": self.market.key, "name": self.market.name, "status": self.status,
            "message": self.message, "bytes_done": min(self.bytes_done, self.bytes_total),
            "bytes_total": self.bytes_total, "years_done": self.years_done,
            "years_total": self.years_total, "speed": speed,
            "eta": left / speed if speed and self.status == "downloading" else None,
        }


class ItemMonitor(Monitor):
    """Feeds one item's progress; blocks while paused and raises when cancelled."""

    def __init__(self, item: Item, running: threading.Event, years: Counter[str]) -> None:
        self.item, self.running, self.pending = item, running, years
        self.lock, self.last = threading.Lock(), time.monotonic()

    def advance(self, size: int) -> None:
        while not self.running.wait(PAUSE_POLL_S) and not self.item.cancel:
            self.last = time.monotonic()
        if self.item.cancel:
            raise Cancelled
        with self.lock:
            now = time.monotonic()
            self.item.seconds += now - self.last
            self.last = now
            self.item.bytes_done += size

    def finished(self, job: Job) -> None:
        year = job.target.name.split("_")[-2]
        with self.lock:
            self.pending[year] -= 1
            if not self.pending[year]:
                self.item.years_done += 1
                if self.item.years_done == self.item.years_total:
                    self.item.status = "converting"


class Queue:
    def __init__(self, context: Callable[[], Context], options: Callable[[int | None, bool], Options]) -> None:
        self.context, self.options = context, options
        self.items: dict[str, Item] = {}
        self.log: deque[str] = deque(maxlen=LOG_LINES)
        self.changed = threading.Condition()
        self.running = threading.Event()
        self.running.set()
        threading.Thread(target=self._work, daemon=True).start()

    def add(self, markets: Sequence[Market], rebuild: bool = False, from_year: int | None = None) -> None:
        with self.changed:
            for market in markets:
                current = self.items.get(market.key)
                if current is None or current.status not in BUSY:
                    self.items.pop(market.key, None)
                    self.items[market.key] = Item(market, rebuild, from_year)
            self.changed.notify_all()

    def pause(self) -> None:
        self.running.clear()

    def resume(self) -> None:
        with self.changed:
            self.running.set()
            self.changed.notify_all()

    def cancel(self, key: str | None = None) -> None:
        """Cancel one market, or everything that is not finished."""
        with self.changed:
            for item_key, item in self.items.items():
                if key in (None, item_key) and item.status in BUSY:
                    item.cancel = True
                    if item.status == "queued":
                        item.status = "cancelled"

    def retry(self) -> None:
        with self.changed:
            again = [i for i in self.items.values() if i.status in ("failed", "cancelled")]
        for item in again:
            self.add([item.market], item.rebuild, item.from_year)

    def busy(self) -> bool:
        with self.changed:
            return any(item.status in BUSY for item in self.items.values())

    def snapshot(self) -> dict[str, object]:
        with self.changed:
            return {"paused": not self.running.is_set(), "log": list(self.log),
                    "items": [item.view() for item in self.items.values()]}

    def _next(self) -> Item:
        with self.changed:
            while True:
                queued = [i for i in self.items.values() if i.status == "queued"]
                if queued and self.running.is_set():
                    queued[0].status = "downloading"
                    return queued[0]
                self.changed.wait()

    def _work(self) -> None:
        while True:
            self._process(self._next())

    def _note(self, item: Item, status: str, message: str) -> None:
        item.status, item.message = status, message
        self.log.append(f"{time.strftime('%H:%M:%S')} {item.market.name}: {status} {message}".rstrip())

    def _process(self, item: Item) -> None:
        try:
            ctx, options = self.context(), self.options(item.from_year, item.rebuild)
            tasks, notes = plan(ctx, [item.market], options)
            if not tasks:
                self._note(item, "done", "; ".join(notes))
                return
            check_space(ctx, tasks, options)
            task = tasks[0]
            sizes = [size for y in task.years.values() for size in (y.bid_bytes, y.ask_bytes)]
            item.bytes_total, item.years_total = sum(sizes), len(task.years)
            years = Counter({str(y): bool(d.bid_bytes) + bool(d.ask_bytes) for y, d in task.years.items()})
            done = install(ctx, task, options, ItemMonitor(item, self.running, years))
            refresh(ctx.data)
            self._note(item, "done", f"{done.rows:,} rows")
        except Cancelled:
            self._note(item, "cancelled", "")
        except Exception as error:  # the worker must survive any failure of one market
            self._note(item, "failed", f"{type(error).__name__}: {error}")
