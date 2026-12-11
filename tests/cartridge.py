"""Client side of the Mega Net protocol, written from the cartridge disassembly.

Each method names the ROM routine it reproduces. This is the test oracle for the server;
it is independent of the server code (it does not import meganet_server.link).
"""

from __future__ import annotations

import asyncio

KEYWORDS = ["item", "sep", "end", "begin", "ready", "welcome", "abril"]  # ROM $178B4


class CartridgeError(Exception):
    pass


class Cartridge:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                 corrupt_first_frame: bool = False, drop_first_ack: bool = False):
        self.r = reader
        self.w = writer
        self.tx_seq = 0
        self.rx_seq = 0
        self.stx_pending = False
        self.rx = bytearray()
        self.rx_pos = 0
        self.corrupt_first_frame = corrupt_first_frame
        self.drop_first_ack = drop_first_ack

    async def getc(self, timeout: float = 5.0) -> int:   # $9A02 + $9AD4
        try:
            return (await asyncio.wait_for(self.r.readexactly(1), timeout))[0]
        except (asyncio.TimeoutError, asyncio.IncompleteReadError) as exc:
            raise CartridgeError("rx timeout/disconnect") from exc

    async def put(self, data: bytes) -> None:             # $9AE2
        self.w.write(data)
        await self.w.drain()

    # -- §3 login ($7EE0) ------------------------------------------------------------

    async def wait_gin(self) -> None:                     # $89AA
        pat, i, matched = b"gin:", 0, False
        while i < len(pat):
            c = await self.getc()
            if matched:
                if c == pat[i]:
                    i += 1
                else:
                    i, matched = 0, False
                    await self.put(b"\r")
            elif c == pat[i]:
                matched, i = True, i + 1

    async def login(self) -> None:
        await self.wait_gin()
        await self.put(b"meganet\r")
        await asyncio.sleep(0.05)                          # 120 VBlanks, prompt not checked
        await self.put(b"guerta\r")
        await self.put(b"MAURICIO")                        # $6DEA
        while (c := await self.getc(20)) not in (0x06, 0x15):
            pass
        if c != 0x06:
            raise CartridgeError("MAURICIO refused")
        await self.put(b"\x10" * 10)                       # training
        while (c := await self.getc(20)) not in (0x06, 0x15):
            pass
        if c != 0x06:
            raise CartridgeError("training refused")
        await self.expect(b"#bemvindo#")                   # $7FB6
        if await self.token() != 4:
            raise CartridgeError("no ready after bemvindo")

    # -- §4 link ---------------------------------------------------------------------

    async def send(self, data: bytes) -> None:             # $8970: chars + flush
        for i in range(0, len(data), 127):
            await self.send_frame(data[i:i + 127])

    async def send_frame(self, data: bytes) -> None:       # $8D24 + $91A8
        s = (self.tx_seq + len(data) + sum(data)) & 0xFFFF
        frame = bytes([2, len(data), self.tx_seq]) + data + bytes([s & 0xFF, s >> 8, 3])
        for _ in range(10):
            if self.corrupt_first_frame:
                self.corrupt_first_frame = False
                await self.put(frame[:-3] + bytes([frame[-3] ^ 0xFF]) + frame[-2:])
            else:
                await self.put(frame)
            try:
                while (c := await self.getc(5)) not in (0x06, 0x15, 0x02):
                    pass
            except CartridgeError:
                continue
            if c == 0x06:
                break
            if c == 0x02:
                self.stx_pending = True
                break
        else:
            raise CartridgeError("frame not acknowledged")
        self.tx_seq = (self.tx_seq + 1) & 0xFF

    async def recv_frame(self) -> bytes:                   # $9024
        for _ in range(10):
            if self.stx_pending:
                self.stx_pending = False
            else:
                while await self.getc() != 2:
                    pass
            length = await self.getc() & 0x7F
            seq = await self.getc()
            data = bytes([await self.getc() for _ in range(length)])
            hi = await self.getc()
            lo = await self.getc()
            s = (length + seq + sum(data)) & 0xFFFF
            if seq == self.rx_seq - 1:
                await self.put(b"\x06")
                continue
            if s == (hi << 8 | lo) and seq == self.rx_seq:
                if self.drop_first_ack:            # simulate a lost ACK: server resends
                    self.drop_first_ack = False
                    continue
                await self.put(b"\x06")
                self.rx_seq += 1
                return data
            await self.put(b"\x15")
        raise CartridgeError("too many bad frames")

    async def sgetc(self) -> int:                          # $8E76 + $8E4E
        while self.rx_pos >= len(self.rx):
            self.rx = bytearray(await self.recv_frame())
            self.rx_pos = 0
        c = self.rx[self.rx_pos]
        self.rx_pos += 1
        return c

    # -- §5.1 stream conventions -----------------------------------------------------

    async def expect(self, pat: bytes) -> None:           # $88EA (naive matcher)
        i, matched = 0, False
        while i < len(pat):
            c = await self.sgetc()
            if matched:
                if c == pat[i]:
                    i += 1
                else:
                    i, matched = 0, False
            elif c == pat[i]:
                matched, i = True, i + 1

    async def token(self) -> int:                          # $884E
        buf, prev = bytearray(), 0
        while len(buf) <= 0x100:
            c = await self.sgetc()
            if c == 0x0D and prev == 0x23:
                break
            prev = c
            buf.append(c)
        text = buf.decode("latin-1")
        for i, k in enumerate(KEYWORDS):
            if k in text:
                return i
        return 7

    async def body(self, maximum: int) -> bytes:           # $8C5C
        out = bytearray()
        while (c := await self.sgetc()) != 0x23:
            if len(out) < maximum and c >= 0x0D:
                out.append(c)
        return bytes(out)

    # -- §5.2 commands ---------------------------------------------------------------

    async def message(self, tokens: int) -> tuple[str, list[int]]:
        await self.expect(b"#message begin#\r")
        text = await self.body(504)
        await self.expect(b"message end#\r")
        return text.decode("latin-1"), [await self.token() for _ in range(tokens)]

    async def identify(self, user: str, pw: str, boot: str = "SSO") -> tuple[str, list[int]]:
        await self.send(f"#id {user} {pw} {boot}#\r".encode("latin-1"))   # $7FEE
        return await self.message(2)

    async def senha(self, user: str, old: str, new: str) -> tuple[str, list[int]]:
        await self.send(f"#senha {user} {old} {new}#\r".encode("latin-1"))
        return await self.message(1)

    async def cadastro(self, fields: list[str]) -> tuple[str, list[int]]:   # $8210
        await self.send(b"#get cadastro#\r")
        assert await self.token() == 4
        await self.send(b"#begin cadastro#\r")
        for f in fields:
            await self.send(f.encode("latin-1") + b"\r")
            await self.send(b"#item#\r")
        await self.send(b"#end cadastro#\r")
        return await self.message(1)

    async def get_mail(self, mails: list[tuple[str, str, str]]) -> None:    # $8668
        await self.send(b"#get mail#\r")
        assert await self.token() == 4
        await self.send(b"#begin mail#\r")
        for i, (to, subject, body) in enumerate(mails):
            await self.send(f"To: {to}\r".encode("latin-1"))
            await self.send(f"Subject: {subject}\r\r".encode("latin-1"))
            await self.send(body.encode("latin-1") + b"\r")
            if i + 1 < len(mails):
                await self.send(b"#sep#\r")
        await self.send(b"#end mail#\r")
        assert await self.token() == 4

    async def receive_list(self, separator: int, budget: int) -> list[bytes]:
        items = []
        while True:
            text = await self.body(budget)
            budget -= len(text) + 1
            items.append(text)
            t = await self.token()
            if t == separator:
                continue
            if t != 2:
                raise CartridgeError(f"unexpected token {t}")
            if await self.token() != 4:
                raise CartridgeError("no ready after list")
            return items

    async def send_mail(self) -> list[bytes]:              # $8542
        await self.send(b"#send mail#\r")
        if await self.token() != 3:
            raise CartridgeError("no begin mail")
        return await self.receive_list(1, 25000)

    async def send_mail_https(self) -> list[bytes]:
        """Receive the v1 empty-list spelling without changing the ROM token reader.

        With no CR between begin/end, token() sees both and prioritizes 'end'.
        Match the begin marker separately, then accept the omitted CR only for
        the documented empty body. Existing send_mail() remains the ROM oracle.
        """
        await self.send(b"#send mail#\r")
        await self.expect(b"#begin mail#")
        c = await self.sgetc()
        if c == 0x23:
            await self.expect(b"end mail#\r")
            if await self.token() != 4:
                raise CartridgeError("no ready after empty list")
            return [b""]
        if c != 0x0D:
            raise CartridgeError("no CR after begin mail")
        return await self.receive_list(1, 25000)

    async def send_news(self, group: str) -> list[bytes]:  # $83B0
        await self.send(f"#send news {group}#\r".encode())
        await self.expect(f"#begin news {group}#\r".encode())
        return await self.receive_list(0, 25000)

    async def bye(self) -> None:
        await self.send(b"#bye#\r")
        self.w.close()
        await self.w.wait_closed()
