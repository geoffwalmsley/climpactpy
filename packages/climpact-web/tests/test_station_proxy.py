"""docker/station-proxy.py, the hosted worker's only way out (#398). Everything here is on this
computer: `localhost` plays NOAA's part."""

import asyncio
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[3] / "docker" / "station-proxy.py"
spec = importlib.util.spec_from_file_location("station_proxy", SCRIPT)
station_proxy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(station_proxy)


def run(client):
    return asyncio.run(asyncio.wait_for(client, 20))


async def talk(request: bytes, then: bytes = b"", hosts=("localhost",), wrong_port=False):
    """What a client gets for ``request`` (with the far server's port for PORT) and, once
    connected, for ``then``; and what the far server got."""
    got = []

    async def far(reader, writer):
        got.append(await reader.readline())
        writer.write(b"record\n" * 50_000)  # more than any buffer
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(far, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    proxy = station_proxy.Proxy(list(hosts), port=1 if wrong_port else port)
    async with server, await proxy.listen("127.0.0.1", 0) as listening:
        address = listening.sockets[0].getsockname()
        reader, writer = await asyncio.open_connection(*address)
        writer.write(request.replace(b"PORT", str(port).encode()))
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
        writer.write(then)
        rest = await asyncio.wait_for(reader.read(), 5)
        writer.close()
    assert proxy.connections == 0
    return head, rest, got


def test_an_allowed_host_is_reached():
    head, rest, got = run(talk(b"CONNECT LocalHost:PORT HTTP/1.1\r\n\r\n", b"hello\n"))
    assert head == b"HTTP/1.1 200 Connected\r\n\r\n"
    assert got == [b"hello\n"] and rest == b"record\n" * 50_000


@pytest.mark.parametrize(
    "request_, status",
    [
        (b"CONNECT example.org:PORT HTTP/1.1\r\n\r\n", b"403"),
        (b"CONNECT 127.0.0.1:PORT HTTP/1.1\r\n\r\n", b"403"),  # the name, not its address
        (b"CONNECT localhost.example.org:PORT HTTP/1.1\r\n\r\n", b"403"),
        (b"CONNECT localhost@example.org:PORT HTTP/1.1\r\n\r\n", b"405"),
        (b"CONNECT localhost:22 HTTP/1.1\r\n\r\n", b"403"),
        (b"GET http://localhost:PORT/ HTTP/1.1\r\n\r\n", b"405"),
        (b"POST / HTTP/1.1\r\nHost: localhost\r\n\r\n", b"405"),
    ],
)
def test_anything_else_is_refused(request_, status):
    head, rest, got = run(talk(request_))
    assert head.split()[1] == status and rest == b"" and got == []


def test_a_host_that_does_not_answer():
    head, _, got = run(
        talk(b"CONNECT localhost:1 HTTP/1.1\r\n\r\n", wrong_port=True)
    )  # nothing listens on port 1
    assert head.split()[1] == b"502" and got == []


def test_a_long_header_is_dropped():
    async def client():
        async with await station_proxy.Proxy([]).listen("127.0.0.1", 0) as listening:
            reader, writer = await asyncio.open_connection(*listening.sockets[0].getsockname())
            writer.write(b"x" * 100_000)
            try:
                return await asyncio.wait_for(reader.read(), 5)
            except ConnectionResetError:
                return b""
            finally:
                writer.close()

    assert run(client()) == b""


def test_an_idle_tunnel_is_closed_but_a_one_way_download_is_not(monkeypatch):
    monkeypatch.setattr(station_proxy, "IDLE_SECONDS", 0.3)

    async def far(reader, writer):
        for _ in range(5):  # 0.5 s in all, with the client silent
            writer.write(b"x")
            await writer.drain()
            await asyncio.sleep(0.1)
        await reader.read()  # then nothing, until the proxy closes
        writer.close()

    async def client():
        async with await asyncio.start_server(far, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            proxy = station_proxy.Proxy(["localhost"], port=port)
            async with await proxy.listen("127.0.0.1", 0) as listening:
                address = listening.sockets[0].getsockname()
                reader, writer = await asyncio.open_connection(*address)
                writer.write(f"CONNECT localhost:{port} HTTP/1.1\r\n\r\n".encode())
                await reader.readuntil(b"\r\n\r\n")
                got = await asyncio.wait_for(reader.read(), 5)
                writer.close()
                return got

    assert run(client()) == b"xxxxx"
