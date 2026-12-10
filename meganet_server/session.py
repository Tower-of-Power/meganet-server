"""One Mega Net connection: host login, handshake, then the #...# session (doc §3, §5)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from . import content
from .link import ACK, DLE, Conn, Link, LinkError, show
from .text import decode, encode_body

READY = b"#ready#\r"
MESSAGE_MAX = 504          # #id / #senha / cadastro reply buffer ($FF0010)
MAILS_PER_CONNECTION = 4   # received-mail pointer array ($FF02B2)


@dataclass
class Mailbox:
    """In-memory mail store, shared by all connections for the server's lifetime."""

    queued: dict[str, list[content.Mail]] = field(default_factory=dict)
    special: list[content.Mail] = field(default_factory=list)

    def deliver(self, mail: content.Mail) -> None:
        local = mail.to.strip().lower().split("@")[0]
        if local in content.SPECIAL_ADDRESSES:
            self.special.append(mail)
        else:
            self.queued.setdefault(local, []).append(mail)

    def pending(self, user: str) -> list[content.Mail]:
        return self.queued.get(user.lower(), [])


def access_code_valid(code: str) -> bool:
    """Same check as the cartridge (ROM $3A0A)."""
    code = code.upper()
    if len(code) < 12:
        return False
    s = sum(code[:10].encode("latin-1"))
    return code[10:12] == "%02X" % (s & 0xFF)


def message_block(text: str) -> bytes:
    body = encode_body(text)[:MESSAGE_MAX - 1]
    return b"#message begin#\r" + body + b"#message end#\r"


class Session:
    def __init__(self, conn: Conn, mailbox: Mailbox, log: logging.Logger,
                 ack_timeout: float = 10.0):
        self.conn = conn
        self.mailbox = mailbox
        self.log = log
        self.link = Link(conn, log, ack_timeout=ack_timeout)
        self.user: str | None = None

    async def run(self) -> None:
        await self.host_login()
        await self.handshake()
        await self.link.send(b"#bemvindo#\r" + READY)
        while True:
            line = decode(await self.link.read_line())
            if not (line.startswith("#") and line.endswith("#")):
                self.log.warning("unexpected line outside a command: %r", line)
                continue
            words = line.strip("#").split(" ")
            verb = " ".join(words[:2])
            if words[0] == "id":
                await self.cmd_id(words[1:])
            elif words[0] == "senha":
                await self.cmd_senha(words[1:])
            elif verb == "get cadastro":
                await self.cmd_cadastro()
            elif verb == "get mail":
                await self.cmd_get_mail()
            elif verb == "send mail":
                await self.cmd_send_mail()
            elif verb == "send news":
                await self.cmd_send_news(words[2] if len(words) > 2 else "")
            elif words[0] == "bye":
                self.log.info("logoff")
                return
            else:
                self.log.warning("unknown command %r", line)

    # -- §3 host login and handshake (raw bytes, before the link layer) ------------

    async def host_login(self) -> None:
        # No lowercase 'g' before "login:": the cartridge answers a stray 'g' with a CR.
        await self.conn.write(b"\r\nMEGA NET\r\n\r\nlogin: ")
        while True:
            user = await self.conn.read_raw_line(120)
            self.log.info("C> login %r", show(user))
            if not user:
                await self.conn.write(b"\r\nlogin: ")
                continue
            await self.conn.write(b"\r\nPassword: ")
            password = await self.conn.read_raw_line(60)
            self.log.info("C> password %r", show(password))
            if user == content.LOGIN_USER and password == content.LOGIN_PASSWORD:
                return
            await self.conn.write(b"\r\nLogin incorrect\r\nlogin: ")

    async def handshake(self) -> None:
        await self.conn.wait_for(b"MAURICIO", 60)
        self.log.info("C> MAURICIO, S> ACK")
        await self.conn.write(bytes([ACK]))
        while (b := await self.conn.read_byte(60)) not in (DLE, 0x00):
            self.log.debug("ignored during training: %02X", b)
        self.log.info("C> training (%02X), S> ACK", b)
        await self.conn.write(bytes([ACK]))

    # -- §5.2 commands -------------------------------------------------------------

    async def cmd_id(self, args: list[str]) -> None:
        user = args[0] if args else ""
        self.user = user
        self.log.info("#id user=%r boot=%r", user, args[2] if len(args) > 2 else None)
        # First token after the message: #abril# unlocks the Abril screen; then #ready#.
        await self.link.send(message_block(content.id_message(user)) + b"#abril#\r" + READY)

    async def cmd_senha(self, args: list[str]) -> None:
        user, old, new = (args + ["", "", ""])[:3]
        self.log.info("#senha user=%r", user)
        await self.link.send(message_block(content.senha_message(user, old, new)) + READY)

    async def cmd_cadastro(self) -> None:
        await self.link.send(READY)
        fields: list[str] = []
        while True:
            line = decode(await self.link.read_line())
            if line == "#end cadastro#":
                break
            if line in ("#begin cadastro#", "#item#"):
                continue
            fields.append(line)
        self.log.info("cadastro: %d fields %r", len(fields), fields)
        name = fields[4] if len(fields) > 4 else ""
        code = fields[6] if len(fields) > 6 else ""
        if name.lower() in content.EXISTING_USERS:
            text = f"ERRO: o nome {name} já existe no MEGA NET. Escolha outro nome."
        elif not access_code_valid(code):
            text = "ERRO: código de acesso inválido."
        else:
            text = f"Cadastro de {name} recebido com sucesso. Bem-vindo ao MEGA NET!"
        await self.link.send(message_block(text) + READY)

    async def cmd_get_mail(self) -> None:
        """Client sends mail (#get mail#: the server gets it)."""
        await self.link.send(READY)
        mails: list[content.Mail] = []
        current: dict[str, list[str]] | None = None
        while True:
            line = decode(await self.link.read_line())
            if line in ("#sep#", "#end mail#"):
                if current is not None:
                    mails.append(self._mail_from(current))
                    current = None
                if line == "#end mail#":
                    break
                continue
            if line == "#begin mail#":
                continue
            if current is None:
                current = {"to": [], "subject": [], "body": []}
            if line.startswith("To: ") and not current["to"]:
                current["to"].append(line[4:])
            elif line.startswith("Subject: ") and not current["subject"]:
                current["subject"].append(line[9:])
            else:
                current["body"].append(line)
        for mail in mails:
            self.log.info("mail from %r to %r subject %r", mail.sender, mail.to, mail.subject)
            self.mailbox.deliver(mail)
        await self.link.send(READY)

    def _mail_from(self, parts: dict[str, list[str]]) -> content.Mail:
        body = parts["body"]
        while body and not body[0].strip():
            body.pop(0)
        while body and not body[-1].strip():
            body.pop()
        return content.Mail(
            sender=self.user or "?",
            to=(parts["to"] or [""])[0].strip(),
            subject=(parts["subject"] or [""])[0].strip(),
            body="\n".join(body),
        )

    async def cmd_send_mail(self) -> None:
        """Client receives mail (#send mail#: the server sends it)."""
        user = self.user or ""
        pending = self.mailbox.pending(user)
        batch = pending[:MAILS_PER_CONNECTION]
        room = MAILS_PER_CONNECTION - len(batch)
        mails = batch + content.welcome_mails(user)[:room]
        bodies = [encode_body(m.render()) for m in mails] or [b""]
        await self.link.send(b"#begin mail#\r" + b"#sep#\r".join(bodies)
                             + b"#end mail#\r" + READY)
        # The last frame was acknowledged: the cartridge holds these now.
        del pending[:len(batch)]
        self.log.info("delivered %d queued + %d fixed mails", len(batch), len(mails) - len(batch))

    async def cmd_send_news(self, group: str) -> None:
        items = [encode_body(t) for t in content.news_items(group)]
        payload = (b"#begin news " + group.encode() + b"#\r" + b"#item#\r".join(items)
                   + b"#end news#\r" + READY)
        self.log.info("news group %s: %d items, %d bytes", group, len(items),
                      sum(len(i) + 1 for i in items))
        await self.link.send(payload)


async def handle(conn: Conn, mailbox: Mailbox, log: logging.Logger,
                 ack_timeout: float = 10.0) -> None:
    try:
        await Session(conn, mailbox, log, ack_timeout).run()
    except LinkError as exc:
        log.warning("connection ended: %s", exc)
