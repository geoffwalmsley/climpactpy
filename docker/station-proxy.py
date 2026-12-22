#!/opt/venv/bin/python
"""The hosted worker's only way out (#398): an HTTP proxy to the hosts it is given.

    station-proxy www.ncei.noaa.gov

It answers ``CONNECT <host>:443`` for those hosts and refuses everything else, on port 3128.
In deploy/compose.yaml the worker is on networks without a route out, one of which it shares
with this. So what the worker can reach is decided here, whatever its own code asks for. The
connection is encrypted from the worker to the host: this passes on bytes it can't read.

Standard library only, and nothing is kept.
"""

from __future__ import annotations

import asyncio
import re
import signal
import sys
import time

PORT = 3128
MAX_CONNECTIONS = 20
HEAD_BYTES = 8192
HEAD_SECONDS = 10
CONNECT_SECONDS = 10  # less than the 15 s that the worker waits for an answer
IDLE_SECONDS = 60
CHUNK = 1 << 16

_CONNECT = re.compile(rb"CONNECT ([A-Za-z0-9.-]{1,253}):(\d{1,5}) HTTP/1\.[01]\r\n")


def log(message: str) -> None:
    print(f"station-proxy: {message}", file=sys.stderr, flush=True)


class Tunnel:
    """Bytes both ways, until either end closes or nothing has moved for a while. A download
    moves them one way only, so the two directions share one clock."""

    def __init__(self) -> None:
        self.moved = time.monotonic()

    async def pump(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while data := await reader.read(CHUNK):
            writer.write(data)
            await writer.drain()
            self.moved = time.monotonic()

    async def idle(self) -> None:
        while (left := self.moved + IDLE_SECONDS - time.monotonic()) > 0:
            await asyncio.sleep(left)

    async def run(self, a: tuple, b: tuple) -> None:
        """Between two (reader, writer) pairs."""
        parts = (self.pump(a[0], b[1]), self.pump(b[0], a[1]), self.idle())
        tasks = [asyncio.create_task(part) for part in parts]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


async def close(writer: asyncio.StreamWriter) -> None:
    writer.close()
    try:
        await asyncio.wait_for(writer.wait_closed(), 5)
    except (OSError, TimeoutError):
        pass


class Proxy:
    def __init__(self, hosts: list[str], port: int = 443):
        self.hosts = {host.lower() for host in hosts}
        self.port = port  # the one port that can be reached
        self.connections = 0

    async def answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        async def refuse(status: str) -> None:
            writer.write(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\n\r\n".encode())
            await writer.drain()

        if self.connections >= MAX_CONNECTIONS:
            return await refuse("503 Too many connections")
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_SECONDS)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError):
            return None  # the health check, or no HTTP
        asked = _CONNECT.match(head)
        if asked is None:
            return await refuse("405 Only CONNECT")
        host, port = asked[1].decode().lower(), int(asked[2])
        if host not in self.hosts or port != self.port:
            log(f"refused {host}:{port}")
            return await refuse("403 Not an allowed host")
        try:
            there, back = await asyncio.wait_for(
                asyncio.open_connection(host, port), CONNECT_SECONDS
            )
        except (OSError, TimeoutError) as exc:
            log(f"no connection to {host}: {exc or type(exc).__name__}")
            return await refuse("502 No connection")
        try:
            writer.write(b"HTTP/1.1 200 Connected\r\n\r\n")
            await Tunnel().run((reader, writer), (there, back))
        finally:
            await close(back)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        try:
            await self.answer(reader, writer)
        except OSError:
            pass  # the client has gone
        finally:
            self.connections -= 1
            await close(writer)

    async def listen(self, address: str = "0.0.0.0", port: int = PORT) -> asyncio.Server:
        return await asyncio.start_server(self.handle, address, port, limit=HEAD_BYTES)


async def main(hosts: list[str]) -> None:
    stop = asyncio.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(signum, stop.set)
    await Proxy(hosts).listen()
    log(f"listening on port {PORT} for {', '.join(hosts)}")
    await stop.wait()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: station-proxy HOST...")
    asyncio.run(main(sys.argv[1:]))
