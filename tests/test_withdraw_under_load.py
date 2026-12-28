"""Withdrawing a service while calls are still in flight."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import pytest
from daffi.exceptions import CallTimeout, Disconnected, TransmissionFailure

from helpers import free_port
from korvo import (
    Client,
    RemoteMethodNotFoundError,
    Router,
    Service,
    TCPTransport,
)

pytestmark = pytest.mark.usefixtures("clean_runtime")

# Client-side fallout when the peer goes away mid-call (node stop / disconnect).
_GONE = (Disconnected, TransmissionFailure, CallTimeout, ConnectionError, OSError)

# One blocked ``hold`` must not starve sibling calls on the shared Daffi node.
_WORKERS = 4


class Gate(Service):
    """Blocks inside ``hold`` until the test opens ``release``."""

    service_name = "gate"

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.finished: list[str] = []

    def hold(self, tag: str) -> str:
        self.entered.set()
        if not self.release.wait(15):
            raise TimeoutError(f"hold({tag!r}) was never released")
        self.finished.append(tag)
        return tag

    def quick(self) -> str:
        return "quick"


class Sibling(Service):
    service_name = "sibling"

    def __init__(self) -> None:
        self.hits = 0
        self._lock = threading.Lock()

    def ping(self) -> int:
        with self._lock:
            self.hits += 1
            return self.hits


WORKER = """
import os, sys, time
from korvo import Service, TCPTransport

class Echo(Service):
    service_name = "echo"
    def pid(self) -> int:
        return os.getpid()
    def hold(self, seconds: float = 0.3) -> int:
        time.sleep(seconds)
        return os.getpid()

service = Echo()
service.connect_to_router(TCPTransport("127.0.0.1", int(sys.argv[1])), workers=4)
print("ready", flush=True)
for line in sys.stdin:
    service.stop()
    print("stopped", flush=True)
    break
"""


def _start_pair(mode: str, started):
    transport = TCPTransport("127.0.0.1", free_port())
    gate, sibling = Gate(), Sibling()
    if mode == "router":
        router = Router()
        router.start(transport)
        started.append(router)
        gate.connect_to_router(transport, workers=_WORKERS)
        sibling.connect_to_router(transport, workers=_WORKERS)
    else:
        gate.start(transport, workers=_WORKERS)
        sibling.start(transport, workers=_WORKERS)
    started.extend([gate, sibling])
    return transport, gate, sibling


def _inflight_hold(transport, tag: str, box: dict) -> threading.Thread:
    def run() -> None:
        try:
            with Client.connect(transport, timeout=15) as client:
                box["value"] = client.service("gate").hold(tag)
        except Exception as exc:  # noqa: BLE001 — recorded for the test
            box["error"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    return thread


@pytest.mark.parametrize("mode", ["direct", "router"])
def test_in_flight_call_finishes_when_sibling_keeps_the_node(mode, started):
    """Stop the held service; the node stays up, so the response can still leave."""
    transport, gate, sibling = _start_pair(mode, started)
    box: dict = {}
    thread = _inflight_hold(transport, "a", box)
    assert gate.entered.wait(5)

    gate.stop()
    with Client.connect(transport, timeout=5) as client:
        with pytest.raises(RemoteMethodNotFoundError):
            client.service("gate").quick()
        assert client.service("sibling").ping() == 1

    gate.release.set()
    thread.join(10)
    assert not thread.is_alive()
    assert box.get("value") == "a"
    assert gate.finished == ["a"]
    assert "error" not in box

    with Client.connect(transport, timeout=5) as client:
        assert client.service("sibling").ping() == 2


@pytest.mark.parametrize("mode", ["direct", "router"])
def test_withdraw_while_sibling_is_under_load(mode, started):
    transport, gate, sibling = _start_pair(mode, started)
    stop = threading.Event()
    errors: list[BaseException] = []

    def hammer(_: int) -> None:
        with Client.connect(transport, timeout=5) as client:
            while not stop.is_set():
                try:
                    client.service("sibling").ping()
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)
                    return

    box: dict = {}
    thread = _inflight_hold(transport, "under-load", box)
    assert gate.entered.wait(5)

    with ThreadPoolExecutor(6) as pool:
        futures = [pool.submit(hammer, n) for n in range(6)]
        time.sleep(0.05)
        gate.stop()
        time.sleep(0.1)
        stop.set()
        for future in as_completed(futures, timeout=10):
            future.result()

    gate.release.set()
    thread.join(10)
    assert not thread.is_alive()
    assert box.get("value") == "under-load"
    assert errors == []
    assert sibling.hits >= 6

    with Client.connect(transport, timeout=5) as client:
        with pytest.raises(RemoteMethodNotFoundError):
            client.service("gate").quick()
        assert client.service("sibling").ping() >= sibling.hits


def test_stopping_sole_direct_service_drops_in_flight_call(started):
    transport = TCPTransport("127.0.0.1", free_port())
    gate = Gate()
    gate.start(transport, workers=_WORKERS)
    started.append(gate)

    box: dict = {}
    thread = _inflight_hold(transport, "solo", box)
    assert gate.entered.wait(5)
    gate.stop()
    gate.release.set()
    thread.join(10)
    assert not thread.is_alive()
    assert "value" not in box
    assert isinstance(box.get("error"), _GONE)


def test_stopping_sole_router_worker_makes_service_unknown(started):
    transport = TCPTransport("127.0.0.1", free_port())
    router = Router()
    router.start(transport)
    started.append(router)
    gate = Gate()
    gate.connect_to_router(transport, workers=_WORKERS)
    started.append(gate)

    box: dict = {}
    thread = _inflight_hold(transport, "solo", box)
    assert gate.entered.wait(5)
    gate.stop()
    gate.release.set()
    thread.join(10)
    assert not thread.is_alive()
    # The worker is gone: the in-flight call is interrupted, and new ones see
    # "not connected" once the router has dropped the callback.
    assert isinstance(box.get("error"), _GONE + (RemoteMethodNotFoundError,))

    with Client.connect(transport, timeout=5) as client:
        with pytest.raises(RemoteMethodNotFoundError, match="not connected"):
            client.service("gate").quick()


def test_replica_withdraw_under_parallel_calls(started):
    """Two processes offer the same name; stopping one mid-flight leaves the other."""
    port = free_port()
    router = Router()
    router.start(TCPTransport("127.0.0.1", port))
    started.append(router)

    workers: list[subprocess.Popen] = []
    for _ in range(2):
        worker = subprocess.Popen(
            [sys.executable, "-c", WORKER, str(port)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        workers.append(worker)
        assert worker.stdout.readline() == "ready\n"

    def _kill_workers() -> None:
        for worker in workers:
            worker.kill()
            worker.communicate()

    started.append(type("KillWorkers", (), {"stop": lambda self: _kill_workers()})())

    transport = TCPTransport("127.0.0.1", port)
    with Client.connect(transport, timeout=5) as probe:
        pids = {probe.service("echo").pid() for _ in range(8)}
    assert len(pids) == 2

    results: list[tuple[str, object]] = []

    # One shared client so the router round-robins across calls (a fresh
    # connection per thread tends to pin the first call of each to the same peer).
    with Client.connect(transport, timeout=15) as client:

        def call(_: int) -> None:
            try:
                results.append(("ok", client.service("echo").hold(0.5)))
            except Exception as exc:  # noqa: BLE001
                results.append(("err", exc))

        with ThreadPoolExecutor(8) as pool:
            futures = [pool.submit(call, n) for n in range(8)]
            time.sleep(0.1)  # let holds enter both workers
            workers[0].stdin.write("stop\n")
            workers[0].stdin.flush()
            assert workers[0].stdout.readline() == "stopped\n"
            for future in as_completed(futures, timeout=20):
                future.result()

    oks = [value for status, value in results if status == "ok"]
    errs = [value for status, value in results if status == "err"]
    assert len(results) == 8
    assert oks, f"expected some successes, got only errors: {errs!r}"
    assert set(oks) <= pids
    for exc in errs:
        assert isinstance(exc, _GONE + (RemoteMethodNotFoundError,))

    with Client.connect(transport, timeout=5) as client:
        after = {client.service("echo").pid() for _ in range(12)}
    assert after == pids - {workers[0].pid}
