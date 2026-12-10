import asyncio
import logging
import unittest

from meganet_server.link import Conn, checksum, client_frame, server_frame
from meganet_server.session import Mailbox, access_code_valid, handle
from meganet_server.text import WIDTH, encode_body, wrap

from tests.cartridge import Cartridge

CADASTRO = [
    "Paulo Teste", "paulinho", "01011983", "M", "paulo", "abc123", "MEGANET12397",
    "0800123456", "Rua Teste", "100", "Centro", "Sao Paulo", "SP", "01000000",
    "1155551234", "", "", "", "", "", "", "", "", "", "", "", "", "", "Mega Drive", "", "3",
]


class LinkUnitTests(unittest.TestCase):
    def test_checksum_byte_order(self):
        data = b"#ready#\r"
        s = checksum(0, data)
        self.assertEqual(server_frame(0, data)[-3:], bytes([s >> 8, s & 0xFF, 3]))
        self.assertEqual(client_frame(0, data)[-3:], bytes([s & 0xFF, s >> 8, 3]))

    def test_access_code(self):
        for code in ("MEGANET12397", "0000000000E0", "F0NO88DPGNAC", "meganet12397"):
            self.assertTrue(access_code_valid(code), code)
        for code in ("000000000000", "MEGANET123", "F0N088DPGNAC"):
            self.assertFalse(access_code_valid(code), code)

    def test_wrap(self):
        text = "palavra " * 40 + "\n\n" + "x" * 80 + "\nação # [teste] ü"
        lines = wrap(text)
        self.assertTrue(all(len(l) <= WIDTH for l in lines))
        body = encode_body(text)
        self.assertNotIn(b"#", body)
        self.assertIn("ação * (teste) u".encode("latin-1"), body)


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.mailbox = Mailbox()
        log = logging.getLogger("test")

        async def on_connect(reader, writer):
            try:
                await handle(Conn(reader, writer, log), self.mailbox, log, ack_timeout=1.0)
            finally:
                writer.close()

        self.server = await asyncio.start_server(on_connect, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()

    async def connect(self, **kw) -> Cartridge:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        cart = Cartridge(reader, writer, **kw)
        await cart.login()
        return cart

    def assert_screen_text(self, data: bytes):
        for line in data.split(b"\r"):
            self.assertLessEqual(len(line), WIDTH, line)
        self.assertNotIn(b"#", data)

    async def test_normal_session(self):
        cart = await self.connect()
        text, tokens = await cart.identify("paulo", "abc123")
        self.assertNotIn("ERRO", text)
        self.assertEqual(tokens, [6, 4])           # #abril#, #ready#
        await cart.get_mail([("paulo@meganet.tectoy.com.br", "oi", "teste de envio"),
                             ("sugestoes@meganet.tectoy.com.br", "ideia", "mais jogos")])
        outros = await cart.send_news("4")
        self.assertEqual(len(outros), 4)
        self.assertTrue(outros[3].startswith(b"PEDIDO DE COMPRA"))
        mails = await cart.send_mail()
        self.assertLessEqual(len(mails), 4)
        self.assertIn(b"teste de envio", mails[0])
        self.assertTrue(mails[0].startswith(b"De: paulo\r"))
        news = await cart.send_news("1")
        for item in outros + mails + news:
            self.assert_screen_text(item)
        self.assertLess(sum(len(i) + 1 for i in outros + mails + news), 25000)
        await cart.bye()
        self.assertEqual(len(self.mailbox.special), 1)
        self.assertEqual(self.mailbox.pending("paulo"), [])   # delivered

    async def test_no_queued_mail_gives_fixed_mails(self):
        cart = await self.connect()
        await cart.identify("novo", "abc123")
        mails = await cart.send_mail()
        self.assertEqual(len(mails), 2)
        await cart.bye()

    async def test_refused_id(self):
        cart = await self.connect()
        text, tokens = await cart.identify("erro", "x")
        self.assertIn("ERRO", text)
        self.assertEqual(tokens[1], 4)
        await cart.bye()

    async def test_cadastro(self):
        cart = await self.connect()
        text, _ = await cart.cadastro(CADASTRO)
        self.assertNotIn("ERRO", text)
        await cart.bye()

    async def test_cadastro_existing_user_and_bad_code(self):
        cart = await self.connect()
        fields = list(CADASTRO)
        fields[4] = "tectoy"
        text, _ = await cart.cadastro(fields)
        self.assertIn("ERRO", text)
        await cart.bye()
        cart = await self.connect()
        fields = list(CADASTRO)
        fields[6] = "000000000000"
        text, _ = await cart.cadastro(fields)
        self.assertIn("ERRO", text)
        await cart.bye()

    async def test_senha(self):
        cart = await self.connect()
        text, tokens = await cart.senha("paulo", "abc123", "xyz789")
        self.assertNotIn("ERRO", text)
        self.assertEqual(tokens, [4])
        await cart.bye()

    async def test_link_recovers_from_bad_checksum_and_lost_ack(self):
        cart = await self.connect(corrupt_first_frame=True, drop_first_ack=False)
        text, _ = await cart.identify("paulo", "abc123")
        self.assertIn("paulo", text)
        cart.drop_first_ack = True              # server must resend the next frame
        news = await cart.send_news("3")
        self.assertEqual(len(news), 2)
        await cart.bye()


if __name__ == "__main__":
    unittest.main()
