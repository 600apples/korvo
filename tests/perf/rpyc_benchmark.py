"""
RPyC vs Korvo performance benchmark — same shape as daffi's
``tests/perf/rpyc_benchmark.py``.

Layouts
-------
1. Direct     — Client → Server / Service  (one TCP hop)
2. Via hop    — RPyC Client → Proxy → Worker
                Korvo Client → Router → Worker

Payload: ``data.json`` (~2.6 KB), echoed unchanged.  Korvo sends MessagePack
(msgspec); RPyC uses brine on the same dict.

Requires::

    pip install rpyc

Run::

    python tests/perf/rpyc_benchmark.py
"""

from __future__ import annotations

import json
import logging
import multiprocessing as mp
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC = _REPO_ROOT / "src"
for path in (_SRC, _REPO_ROOT):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

_DATA_FILE = Path(__file__).parent / "data.json"

N = 100_000
WARMUP = 20
TIMEOUT = 30
HOST = "127.0.0.1"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def _wait_for_port(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((HOST, port), timeout=0.1):
                return
        except OSError:
            time.sleep(0.05)
    raise TimeoutError(
        f"Server on {HOST}:{port} did not become ready within {timeout}s"
    )


def _silence() -> None:
    dn = os.open(os.devnull, os.O_WRONLY)
    os.dup2(dn, 1)
    os.dup2(dn, 2)
    os.close(dn)
    logging.disable(logging.CRITICAL)


def _report(label: str, latencies_ms: list[float]) -> float:
    n = len(latencies_ms)
    total_s = sum(latencies_ms) / 1_000
    rate = n / total_s
    print(f"  {label}: {total_s:.3f} s for {n} calls  ({rate:.0f} calls/s)")
    return rate


def _measure(tag: str, call) -> list[float]:
    print(f"  [{tag}] warming up ({WARMUP} calls)…", end="", flush=True)
    for _ in range(WARMUP):
        call()
    print(" done")
    print(f"  [{tag}] measuring {N} calls…", end="", flush=True)
    latencies: list[float] = []
    for _ in range(N):
        t0 = time.perf_counter()
        call()
        latencies.append((time.perf_counter() - t0) * 1_000)
    print(" done")
    return latencies


# ── RPyC ──────────────────────────────────────────────────────────────────────


def _proc_rpyc_server(port: int) -> None:
    _silence()
    import rpyc
    from rpyc.utils.server import ThreadedServer

    class EchoService(rpyc.Service):
        def exposed_echo(self, payload):
            return payload

    ThreadedServer(
        EchoService,
        hostname=HOST,
        port=port,
        protocol_config={"allow_public_attrs": True},
    ).start()


def _proc_rpyc_worker(port: int) -> None:
    _proc_rpyc_server(port)


def _proc_rpyc_proxy(proxy_port: int, worker_port: int) -> None:
    _silence()
    import rpyc
    from rpyc.utils.server import ThreadedServer

    _backend: list = []

    class ProxyService(rpyc.Service):
        def on_connect(self, conn):
            if not _backend:
                _backend.append(
                    rpyc.connect(HOST, worker_port, config={"allow_public_attrs": True})
                )

        def exposed_echo(self, payload):
            return _backend[0].root.echo(payload)

    ThreadedServer(
        ProxyService,
        hostname=HOST,
        port=proxy_port,
        protocol_config={"allow_public_attrs": True},
    ).start()


def bench_rpyc_direct(data: dict) -> list[float]:
    import rpyc

    port = _free_port()
    proc = mp.Process(target=_proc_rpyc_server, args=(port,), daemon=True)
    proc.start()
    try:
        _wait_for_port(port)
        conn = rpyc.connect(
            HOST,
            port,
            config={"allow_public_attrs": True, "sync_request_timeout": TIMEOUT},
        )
        svc = conn.root
        try:
            return _measure("rpyc-direct", lambda: svc.echo(data))
        finally:
            conn.close()
    finally:
        proc.terminate()
        proc.join(timeout=5)


def bench_rpyc_via_proxy(data: dict) -> list[float]:
    import rpyc

    worker_port = _free_port()
    proxy_port = _free_port()
    worker_proc = mp.Process(target=_proc_rpyc_worker, args=(worker_port,), daemon=True)
    proxy_proc = mp.Process(
        target=_proc_rpyc_proxy, args=(proxy_port, worker_port), daemon=True
    )
    worker_proc.start()
    try:
        _wait_for_port(worker_port)
        proxy_proc.start()
        _wait_for_port(proxy_port)
        time.sleep(0.1)
        conn = rpyc.connect(
            HOST,
            proxy_port,
            config={"allow_public_attrs": True, "sync_request_timeout": TIMEOUT},
        )
        svc = conn.root
        try:
            return _measure("rpyc-proxy", lambda: svc.echo(data))
        finally:
            conn.close()
    finally:
        proxy_proc.terminate()
        proxy_proc.join(timeout=5)
        worker_proc.terminate()
        worker_proc.join(timeout=5)


# ── Korvo ─────────────────────────────────────────────────────────────────────


def _proc_korvo_service(port: int) -> None:
    _silence()
    from korvo import Service, TCPTransport

    class Echo(Service):
        service_name = "echo"

        def echo(self, payload: dict[str, Any]) -> dict[str, Any]:
            return payload

    service = Echo()
    service.start(TCPTransport(HOST, port), workers=4)
    service.join()


def _proc_korvo_router(port: int) -> None:
    _silence()
    from korvo import Router, TCPTransport

    router = Router()
    router.start(TCPTransport(HOST, port))
    router.join()


def _proc_korvo_worker(port: int) -> None:
    _silence()
    from korvo import Service, TCPTransport

    class Echo(Service):
        service_name = "echo"

        def echo(self, payload: dict[str, Any]) -> dict[str, Any]:
            return payload

    service = Echo()
    service.connect_to_router(TCPTransport(HOST, port), workers=4)
    try:
        while True:
            time.sleep(1)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        service.stop()


def bench_korvo_direct(data: dict) -> list[float]:
    from korvo import Client, TCPTransport

    port = _free_port()
    proc = mp.Process(target=_proc_korvo_service, args=(port,), daemon=True)
    proc.start()
    try:
        _wait_for_port(port)
        time.sleep(0.15)
        with Client.connect(
            TCPTransport(HOST, port), timeout=TIMEOUT
        ) as client:
            echo = client.service("echo").echo
            return _measure("korvo-direct", lambda: echo(data))
    finally:
        proc.terminate()
        proc.join(timeout=5)


def bench_korvo_via_router(data: dict) -> list[float]:
    from korvo import Client, TCPTransport

    port = _free_port()
    router_proc = mp.Process(target=_proc_korvo_router, args=(port,), daemon=True)
    worker_proc = mp.Process(target=_proc_korvo_worker, args=(port,), daemon=True)
    router_proc.start()
    try:
        _wait_for_port(port)
        worker_proc.start()
        time.sleep(0.4)
        with Client.connect(
            TCPTransport(HOST, port), timeout=TIMEOUT
        ) as client:
            echo = client.service("echo").echo
            return _measure("korvo-router", lambda: echo(data))
    finally:
        worker_proc.terminate()
        worker_proc.join(timeout=5)
        router_proc.terminate()
        router_proc.join(timeout=5)


def main() -> None:
    logging.disable(logging.INFO)
    try:
        import rpyc as _rpyc
    except ImportError:
        print("rpyc not installed — pip install rpyc", file=sys.stderr)
        sys.exit(1)

    from korvo import __version__ as korvo_version

    data = json.loads(_DATA_FILE.read_text())
    payload_bytes = len(json.dumps(data).encode())

    print(f"\nRPyC {_rpyc.__version__} vs Korvo {korvo_version}  —  {N} sequential rpc calls")
    print(
        f"host: {HOST}   warmup: {WARMUP}   payload: {_DATA_FILE.name} ({payload_bytes} bytes JSON)"
    )
    print("Korvo wire=MessagePack (msgspec)  |  RPyC wire=brine\n")

    print("── Direct (Client → Server/Service) ─────────────────────")
    print("  RPyC")
    rpyc_direct = _report("RPyC direct", bench_rpyc_direct(data))
    print("  Korvo")
    korvo_direct = _report("Korvo direct", bench_korvo_direct(data))

    print("\n── Via hop (Proxy / Router) ─────────────────────────────")
    print("  RPyC")
    rpyc_hop = _report("RPyC proxy", bench_rpyc_via_proxy(data))
    print("  Korvo")
    korvo_hop = _report("Korvo router", bench_korvo_via_router(data))

    print("\n── Summary (calls/s) ───────────────────────────────────")
    print(f"  {'layout':<10}  {'RPyC':>10}  {'Korvo':>10}  {'Korvo vs RPyC':>14}")
    print(
        f"  {'----------':<10}  {'----------':>10}  {'----------':>10}  {'--------------':>14}"
    )
    print(
        f"  {'Direct':<10}  {rpyc_direct:>10.0f}  {korvo_direct:>10.0f}  "
        f"{korvo_direct / rpyc_direct:>13.2f}×"
    )
    print(
        f"  {'Via hop':<10}  {rpyc_hop:>10.0f}  {korvo_hop:>10.0f}  "
        f"{korvo_hop / rpyc_hop:>13.2f}×"
    )
    print()


if __name__ == "__main__":
    mp.set_start_method("spawn", force=True)
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(1)
