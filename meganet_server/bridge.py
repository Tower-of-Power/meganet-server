"""TCP gateway: terminate login/link locally and relay session bytes over HTTPS."""
from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import json
import logging
import time
import urllib.error
import urllib.request

from .link import ACK, ETX, MAX_PAYLOAD, MAX_TRIES, NAK, STX, Conn, LinkError, checksum, server_frame
from .session import handshake, host_login

# Cloudflare's browser integrity check rejects the default Python-urllib agent.
USER_AGENT = 'meganet-bridge/1'


class DuplexLink:
    """Only pump reads the socket. Transmit and receive can progress together."""
    def __init__(self, conn: Conn, log: logging.Logger, ack_timeout: float = 10):
        self.conn, self.log, self.ack_timeout = conn, log, ack_timeout
        self.acks: asyncio.Queue = asyncio.Queue()
        self.frames: asyncio.Queue = asyncio.Queue()
        self.tx_seq = self.rx_seq = 0

    async def pump(self):
        bad = 0
        try:
            while True:
                c = await self.conn.read_byte(120)
                if c in (ACK, NAK):
                    self.acks.put_nowait(c)
                elif c == STX:
                    length = await self.conn.read_byte(5)
                    seq = await self.conn.read_byte(5)
                    data = bytes([await self.conn.read_byte(5) for _ in range(length & 127)])
                    lo, hi, etx = [await self.conn.read_byte(5) for _ in range(3)]
                    ok = (lo | hi << 8) == checksum(seq, data) and length <= MAX_PAYLOAD
                    if etx != ETX:
                        self.log.warning('frame without ETX (got %02X)', etx)
                    if ok and seq == (self.rx_seq - 1) & 255:
                        await self.conn.write(bytes([ACK]))
                    elif ok and seq == self.rx_seq:
                        await self.conn.write(bytes([ACK]))
                        self.rx_seq = (self.rx_seq + 1) & 255
                        self.frames.put_nowait(data)
                        bad = 0
                    else:
                        await self.conn.write(bytes([NAK]))
                        bad += 1
                        if bad >= MAX_TRIES:
                            raise LinkError('too many bad frames')
        except (LinkError, OSError) as exc:
            # Wake both consumers immediately on disconnect or failed receive.
            self.acks.put_nowait(exc)
            self.frames.put_nowait(exc)

    async def send(self, data: bytes):
        for i in range(0, len(data), MAX_PAYLOAD):
            frame = server_frame(self.tx_seq, data[i:i + MAX_PAYLOAD])
            for _ in range(MAX_TRIES):
                await self.conn.write(frame)
                try:
                    ack = await asyncio.wait_for(self.acks.get(), self.ack_timeout)
                except asyncio.TimeoutError:
                    continue
                if isinstance(ack, Exception):
                    raise ack
                if ack == ACK:
                    self.tx_seq = (self.tx_seq + 1) & 255
                    break
            else:
                raise LinkError('frame not acknowledged')

    async def receive(self):
        first = await asyncio.wait_for(self.frames.get(), 120)
        if isinstance(first, Exception):
            raise first
        parts = [first]
        while not self.frames.empty():
            part = self.frames.get_nowait()
            if isinstance(part, Exception):
                self.frames.put_nowait(part)
                break
            parts.append(part)
        return b''.join(parts)


async def exchange(url: str, state: str | None, acked: int | None, data: bytes, log: logging.Logger):
    payload = json.dumps(dict(v=1, state=state, acked=acked, data=base64.b64encode(data).decode())).encode()

    def post():
        req = urllib.request.Request(url.rstrip('/') + '/v1/exchange', payload, {'Content-Type': 'application/json', 'User-Agent': USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.load(response)

    start, out = time.monotonic(), b''
    try:
        for attempt in range(4):  # initial request plus three retries
            try:
                result = await asyncio.to_thread(post)
                out = base64.b64decode(result['data'], validate=True)
                return result, out
            except (urllib.error.URLError, OSError) as exc:
                if isinstance(exc, urllib.error.HTTPError):
                    exc.close()
                    if exc.code < 500:
                        raise
                if attempt == 3:
                    raise
                await asyncio.sleep(0.25 * 2 ** attempt)
    finally:
        log.info('exchange in=%d out=%d ms=%.0f', len(data), len(out), (time.monotonic()-start)*1000)


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, url: str,
                 log: logging.Logger | None = None, ack_timeout: float = 10):
    log = log or logging.getLogger('meganet.bridge')
    pump = None
    try:
        conn = Conn(reader, writer, log)
        await host_login(conn, log)
        await handshake(conn, log)
        link = DuplexLink(conn, log, ack_timeout)
        pump = asyncio.create_task(link.pump())
        state, acked, data = None, None, b''
        while True:
            result, out = await exchange(url, state, acked, data, log)
            state = result['state']
            await link.send(out)
            if out:
                acked = result['response']
            if result['hangup']:
                # The pump remains the sole reader until the modem closes.
                while True:
                    await link.receive()
            data = await link.receive()
    except (LinkError, OSError, asyncio.TimeoutError, ValueError, KeyError) as exc:
        log.info('connection ended: %s', exc)
    finally:
        if pump:
            pump.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pump
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()


async def serve(host: str, port: int, url: str):
    server = await asyncio.start_server(lambda r, w: handle(r, w, url), host, port)
    logging.getLogger('meganet.bridge').info('listening on %s', server.sockets[0].getsockname())
    async with server:
        await server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True, help='Worker base URL, e.g. https://meganet.topemu.org')
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=1995)
    parser.add_argument('-v', '--verbose', action='store_true')
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format='%(asctime)s %(name)s %(levelname)s %(message)s')
    try:
        asyncio.run(serve(args.host, args.port, args.url))
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
