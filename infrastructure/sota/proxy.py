"""Forward only Gemini CONNECT tunnels to the configured private upstream."""

import asyncio
from contextlib import suppress
from pathlib import Path
import signal
import socket
import ssl
import sys
from urllib.parse import urlsplit


HOST = "generativelanguage.googleapis.com"
TARGET = f"{HOST}:443"
REQUEST = f"CONNECT {TARGET} HTTP/1.1\r\nHost: {TARGET}\r\n\r\n".encode("ascii")
UPSTREAM_PATH = Path("/run/secrets/upstream")


def load_upstream():
    endpoint = urlsplit(UPSTREAM_PATH.read_text(encoding="ascii").strip())
    if (endpoint.scheme not in {"http", "https"} or not endpoint.port or not endpoint.hostname
            or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment
            or endpoint.path not in {"", "/"}):
        raise ValueError("Invalid upstream address")
    return endpoint.hostname, endpoint.port, endpoint.scheme == "https"


async def headers(reader):
    return await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 4)


def connected(header):
    return header.split(b"\r\n", 1)[0].split()[1:2] == [b"200"]


async def copy(reader, writer):
    while data := await asyncio.wait_for(reader.read(65536), 150):
        writer.write(data)
        await asyncio.wait_for(writer.drain(), 10)


async def close(writer):
    writer.close()
    with suppress(OSError, TimeoutError):
        await asyncio.wait_for(writer.wait_closed(), 2)


async def tunnel(reader, writer, upstream, readiness):
    peer = None
    replied = False
    try:
        request = (await headers(reader)).split(b"\r\n", 1)[0].split()
        if request == [b"GET", b"/ready", b"HTTP/1.1"]:
            status = b"200 OK" if readiness.is_set() else b"503 Service Unavailable"
            writer.write(b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            return
        if request not in ([b"CONNECT", TARGET.encode(), b"HTTP/1.1"],
                           [b"CONNECT", TARGET.encode(), b"HTTP/1.0"]):
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            return
        # Only the local TLS monitor may probe while external clients are paused.
        if not readiness.is_set() and writer.get_extra_info("peername")[0] != "127.0.0.1":
            raise OSError("Proxy disconnected")
        host, port, tls = upstream
        remote, peer = await asyncio.wait_for(asyncio.open_connection(host, port, ssl=tls, limit=8192), 3)
        peer.write(REQUEST)
        await peer.drain()
        if not connected(await headers(remote)):
            raise OSError("Upstream refused the tunnel")
        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        replied = True
        await writer.drain()
        jobs = (asyncio.create_task(copy(reader, peer)), asyncio.create_task(copy(remote, writer)))
        try:
            await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
    except (OSError, EOFError, ValueError, asyncio.LimitOverrunError):
        if not replied:
            with suppress(OSError):
                writer.write(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
    finally:
        if peer is not None:
            await close(peer)
        await close(writer)


async def serve(upstream):
    slots = asyncio.Semaphore(16)
    readiness = asyncio.Event()
    stopping = asyncio.Event()
    active = set()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stopping.set)

    async def accept(reader, writer):
        if slots.locked():
            await close(writer)
            return
        task = asyncio.current_task()
        active.add(task)
        try:
            async with slots:
                await tunnel(reader, writer, upstream, readiness)
        finally:
            active.discard(task)

    async def monitor():
        while True:
            try:
                await asyncio.to_thread(tls_check)
                readiness.set()
            except OSError:
                readiness.clear()
            await asyncio.sleep(4)

    server = await asyncio.start_server(accept, ["0.0.0.0", "::"], 8080, limit=8192)
    async with server:
        check = asyncio.create_task(monitor())
        try:
            await stopping.wait()
        finally:
            check.cancel()
            for task in active:
                task.cancel()
            await asyncio.gather(check, *active, return_exceptions=True)


def tls_check():
    with socket.create_connection(("127.0.0.1", 8080), timeout=3) as connection:
        connection.sendall(REQUEST)
        with connection.makefile("rb", buffering=0) as response:
            if not connected(response.readline(1024)):
                raise OSError("Proxy disconnected")
            for _ in range(32):
                if response.readline(1024) == b"\r\n":
                    with ssl.create_default_context().wrap_socket(connection, server_hostname=HOST):
                        return
            raise OSError("Invalid proxy response")


def health():
    with socket.create_connection(("127.0.0.1", 8080), timeout=3) as connection:
        connection.sendall(b"GET /ready HTTP/1.1\r\nHost: localhost\r\n\r\n")
        with connection.makefile("rb", buffering=0) as response:
            if not connected(response.readline(1024)):
                raise OSError("Proxy disconnected")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["health"]:
            health()
        else:
            asyncio.run(serve(load_upstream()))
    except (OSError, ValueError, RuntimeError):
        print("Sota proxy unavailable", file=sys.stderr)
        raise SystemExit(1) from None
