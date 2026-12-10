"""Byte transport and the framed link layer (protocol doc §3-§4).

Frame on the wire:

    client -> server:  02 LEN SEQ DATA[LEN] SUM_LO SUM_HI 03
    server -> client:  02 LEN SEQ DATA[LEN] SUM_HI SUM_LO 03
    SUM = (SEQ + LEN + sum(DATA)) & 0xFFFF

The checksum byte order is reversed between the two directions: the cartridge sends the
low byte first (ROM $8DEC) and reads the high byte first (ROM $9106).
Stop-and-wait, 8-bit sequence numbers starting at 0, ACK 06 / NAK 15, 10 tries.
"""

from __future__ import annotations

import asyncio
import logging

STX = 0x02
ETX = 0x03
ACK = 0x06
DLE = 0x10
NAK = 0x15
MAX_PAYLOAD = 127
MAX_TRIES = 10


class LinkError(Exception):
    """The link cannot continue (timeout, too many retries, disconnect)."""


def checksum(seq: int, data: bytes) -> int:
    return (seq + len(data) + sum(data)) & 0xFFFF


def server_frame(seq: int, data: bytes) -> bytes:
    """A frame as the server sends it (checksum high byte first)."""
    if len(data) > MAX_PAYLOAD:
        raise ValueError("payload too long")
    s = checksum(seq, data)
    return bytes([STX, len(data), seq]) + data + bytes([s >> 8, s & 0xFF, ETX])


def client_frame(seq: int, data: bytes) -> bytes:
    """A frame as the cartridge sends it (checksum low byte first)."""
    if len(data) > MAX_PAYLOAD:
        raise ValueError("payload too long")
    s = checksum(seq, data)
    return bytes([STX, len(data), seq]) + data + bytes([s & 0xFF, s >> 8, ETX])


def show(data: bytes) -> str:
    """Readable form of protocol bytes for logs."""
    out = []
    for b in data:
        if b == 0x0D:
            out.append("\\r")
        elif b == 0x0A:
            out.append("\\n")
        elif 0x20 <= b < 0x7F or b >= 0xA0:
            out.append(chr(b))
        else:
            out.append("<%02X>" % b)
    return "".join(out)


class Conn:
    """A TCP connection seen as a byte stream with per-byte timeouts."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                 log: logging.Logger):
        self.reader = reader
        self.writer = writer
        self.log = log

    async def read_byte(self, timeout: float) -> int:
        try:
            data = await asyncio.wait_for(self.reader.readexactly(1), timeout)
        except asyncio.IncompleteReadError as exc:
            raise LinkError("disconnected") from exc
        except asyncio.TimeoutError as exc:
            raise LinkError("timeout after %.0f s" % timeout) from exc
        return data[0]

    async def write(self, data: bytes) -> None:
        self.writer.write(data)
        await self.writer.drain()

    async def read_raw_line(self, timeout: float) -> bytes:
        """Raw (pre-link) line ending in CR; LF is ignored."""
        line = bytearray()
        while True:
            b = await self.read_byte(timeout)
            if b == 0x0D:
                return bytes(line)
            if b != 0x0A:
                line.append(b)

    async def wait_for(self, pattern: bytes, timeout: float) -> None:
        """Discard raw bytes until ``pattern`` has been seen."""
        window = b""
        while not window.endswith(pattern):
            window = (window + bytes([await self.read_byte(timeout)]))[-len(pattern):]


class Link:
    """Server side of the framed link, exposing a byte stream of client payload."""

    def __init__(self, conn: Conn, log: logging.Logger, ack_timeout: float = 10.0):
        self.conn = conn
        self.log = log
        self.ack_timeout = ack_timeout
        self.tx_seq = 0
        self.rx_seq = 0
        self.rx_buffer = bytearray()

    # -- receive -------------------------------------------------------------------

    async def recv_frame(self, timeout: float) -> bytes:
        bad = 0
        while True:
            stray = bytearray()
            while (b := await self.conn.read_byte(timeout)) != STX:
                stray.append(b)
            if stray:
                self.log.debug("ignored before STX: %s", show(stray))
            length = await self.conn.read_byte(5)
            seq = await self.conn.read_byte(5)
            data = bytes([await self.conn.read_byte(5) for _ in range(length & 0x7F)])
            lo = await self.conn.read_byte(5)
            hi = await self.conn.read_byte(5)
            etx = await self.conn.read_byte(5)
            ok = (lo | hi << 8) == checksum(seq, data) and length <= MAX_PAYLOAD
            if etx != ETX:
                self.log.warning("frame without ETX (got %02X)", etx)
            if ok and seq == (self.rx_seq - 1) & 0xFF:
                self.log.info("C> dup  seq=%d (acked, dropped)", seq)
                await self.conn.write(bytes([ACK]))
                continue
            if ok and seq == self.rx_seq:
                await self.conn.write(bytes([ACK]))
                self.log.info("C> frame seq=%d %r", seq, show(data))
                self.rx_seq = (self.rx_seq + 1) & 0xFF
                return data
            bad += 1
            self.log.warning("C> bad frame seq=%d expected=%d checksum_ok=%s -> NAK",
                             seq, self.rx_seq, ok)
            await self.conn.write(bytes([NAK]))
            if bad >= MAX_TRIES:
                raise LinkError("too many bad frames")

    async def read_line(self, timeout: float = 120.0) -> bytes:
        """Next CR-terminated line of client payload (CR removed)."""
        while b"\r" not in self.rx_buffer:
            self.rx_buffer += await self.recv_frame(timeout)
        line, _, rest = bytes(self.rx_buffer).partition(b"\r")
        self.rx_buffer = bytearray(rest)
        return line

    # -- transmit ------------------------------------------------------------------

    async def send_frame(self, data: bytes) -> None:
        frame = server_frame(self.tx_seq, data)
        for attempt in range(1, MAX_TRIES + 1):
            await self.conn.write(frame)
            self.log.info("S> frame seq=%d try=%d %r", self.tx_seq, attempt, show(data))
            try:
                while True:
                    b = await self.conn.read_byte(self.ack_timeout)
                    if b in (ACK, NAK):
                        break
            except LinkError as exc:
                if "disconnected" in str(exc):
                    raise
                self.log.warning("no ACK for seq=%d, resending", self.tx_seq)
                continue
            if b == ACK:
                self.tx_seq = (self.tx_seq + 1) & 0xFF
                return
            self.log.warning("NAK for seq=%d, resending", self.tx_seq)
        raise LinkError("frame seq=%d not acknowledged" % self.tx_seq)

    async def send(self, data: bytes) -> None:
        """Send payload bytes, split into frames of at most 127 bytes."""
        for i in range(0, len(data), MAX_PAYLOAD):
            await self.send_frame(data[i:i + MAX_PAYLOAD])
