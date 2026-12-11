"""Local Wrangler/D1 integration tests driven by the unchanged cartridge oracle."""
import asyncio
import base64
import json
import logging
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from meganet_server.bridge import handle
from tests.cartridge import Cartridge
from tests.test_session import CADASTRO

ROOT = Path(__file__).resolve().parents[1]
WRANGLER = shutil.which('wrangler')
if WRANGLER is None:
    raise unittest.SkipTest('Worker tests require Wrangler 4.x on PATH')
ENV = {**os.environ, 'XDG_CONFIG_HOME': str(ROOT / '.work/xdg'), 'WRANGLER_SEND_METRICS': 'false'}


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def http(url, payload=None, method=None, headers=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data, {'Content-Type': 'application/json', **(headers or {})}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read()


class CheckedCartridge(Cartridge):
    """Apply screen assertions to every item without changing the ROM oracle."""
    @staticmethod
    def screen(data):
        assert b'#' not in data, data
        assert all(len(line) <= 35 for line in data.split(b'\r')), data

    async def message(self, tokens):
        text, result = await super().message(tokens)
        self.screen(text.encode('latin-1'))
        return text, result

    async def receive_list(self, separator, budget):
        items = await super().receive_list(separator, budget)
        for item in items:
            self.screen(item)
        return items


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def wrangler(cls, *args):
        return subprocess.run([WRANGLER, *args], cwd=ROOT / 'worker', env=ENV,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=True)

    @classmethod
    def setUpClass(cls):
        cls.storage = tempfile.TemporaryDirectory(prefix='meganet-worker-')
        cls.addClassCleanup(cls.storage.cleanup)
        cls.wrangler('d1', 'migrations', 'apply', 'meganet', '--local', '--persist-to', cls.storage.name)
        cls.output = tempfile.TemporaryFile(mode='w+')
        cls.addClassCleanup(cls.output.close)
        cls.port = free_port()
        cls.url = f'http://127.0.0.1:{cls.port}'
        cls.proc = subprocess.Popen([WRANGLER, 'dev', '--ip', '127.0.0.1', '--port', str(cls.port),
                                    '--persist-to', cls.storage.name, '--var', 'STATE_KEY:test-key'],
                                   cwd=ROOT / 'worker', env=ENV, stdout=cls.output,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        cls.addClassCleanup(cls.stop_worker)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                if http(cls.url + '/v1/health')[0] == 200:
                    return
            except OSError:
                pass
            if cls.proc.poll() is not None:
                break
            time.sleep(.1)
        cls.output.seek(0)
        raise RuntimeError('Wrangler failed to start:\n' + cls.output.read())

    @classmethod
    def stop_worker(cls):
        if cls.proc.poll() is None:
            os.killpg(cls.proc.pid, signal.SIGTERM)
            try:
                cls.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(cls.proc.pid, signal.SIGKILL)
                cls.proc.wait()

    async def asyncSetUp(self):
        # Independent scenarios share one local runtime, but each gets a fresh DB.
        await asyncio.to_thread(self.wrangler, 'd1', 'execute', 'meganet', '--local', '--persist-to',
                                self.storage.name, '--command', 'DELETE FROM users; DELETE FROM mails; DELETE FROM mail_sends;')
        self.connections, self.tasks = [], set()

        async def connection(r, w):
            task = asyncio.current_task()
            self.tasks.add(task)
            try:
                await handle(r, w, self.url, logging.getLogger('worker-test'), ack_timeout=.2)
            finally:
                self.tasks.discard(task)

        self.server = await asyncio.start_server(connection, '127.0.0.1', 0)
        self.bridge_port = self.server.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        for c in self.connections:
            c.w.close()
            await c.w.wait_closed()
        self.server.close()
        await self.server.wait_closed()
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def connect(self, **kw):
        r, w = await asyncio.open_connection('127.0.0.1', self.bridge_port)
        c = CheckedCartridge(r, w, **kw)
        self.connections.append(c)
        await c.login()
        return c

    async def login(self, name, password='abc123'):
        c = await self.connect()
        text, tokens = await c.identify(name, password)
        self.assertNotIn('ERRO', text)
        self.assertEqual(tokens, [6, 4])
        return c, text

    async def test_01_account_welcome_and_confirmation(self):
        c, text = await self.login('welcome1')
        self.assertIn('criada agora', text)
        mail = await c.send_mail_https()
        self.assertEqual(len(mail), 1)
        self.assertIn(b'Bem-vindo ao MEGA NET!', mail[0])
        await c.bye()
        c, text = await self.login('welcome1')
        self.assertIn('Bem-vindo de volta', text)
        self.assertEqual(await c.send_mail_https(), [b''])
        await c.bye()

    async def test_02_wrong_password(self):
        c, _ = await self.login('wrong2')
        await c.bye()
        c = await self.connect()
        text, tokens = await c.identify('wrong2', 'wrong')
        self.assertIn('ERRO', text)
        self.assertEqual(tokens, [6, 4])
        self.assertEqual(await c.send_mail_https(), [b''])
        await c.bye()

    async def test_03_local_addresses(self):
        b, _ = await self.login('b3')
        await b.send_mail_https()  # consume welcome
        await b.bye()
        a, _ = await self.login('a3')
        await a.get_mail([(to, 'oi', f'corpo {i}') for i, to in enumerate(
            ['B3', 'b3@meganet.topemu.org', 'b3@meganet.tectoy.com.br'])])
        await a.bye()
        b, _ = await self.login('B3')
        mails = await b.send_mail_https()
        self.assertEqual(len(mails), 3)
        for i, mail in enumerate(mails):
            self.assertIn(f'corpo {i}'.encode(), mail)
        await b.bye()
        b, _ = await self.login('b3')
        self.assertEqual(await b.send_mail_https(), [b''])
        await b.bye()

    async def test_04_bounces_and_reply(self):
        c, _ = await self.login('bounce4')
        await c.send_mail_https()
        await c.get_mail([('unknown4', 'oi', 'original'), ('x@example.com', 'fora', 'original'),
                          ('sugestoes@meganet.tectoy.com.br', 'ideia', 'mais jogos')])
        mails = await c.send_mail_https()
        self.assertEqual(len(mails), 3)
        self.assertIn(b'MAILER-DAEMON', mails[0])
        self.assertIn('desconhecido'.encode(), mails[0])
        self.assertIn(b'fora do MEGA NET', mails[1])
        self.assertIn('Recebemos a sua sugestão'.encode('latin-1'), mails[2])
        await c.bye()

    async def test_05_cadastro(self):
        fields = list(CADASTRO)
        fields[4] = 'cadastro5'
        c = await self.connect()
        text, tokens = await c.cadastro(fields)
        self.assertNotIn('ERRO', text)
        self.assertEqual(tokens, [4])
        await c.bye()
        for code, password, ok in [('000000000000','abc123',False), (fields[6],'wrong',False),
                                    (fields[6],'abc123',True)]:
            c = await self.connect()
            f = list(fields)
            f[5], f[6] = password, code
            text, _ = await c.cadastro(f)
            self.assertEqual('ERRO' not in text, ok)
            await c.bye()

    async def test_06_password(self):
        c, _ = await self.login('password6')
        text, tokens = await c.senha('password6', 'abc123', 'xyz789')
        self.assertNotIn('ERRO', text)
        self.assertEqual(tokens, [4])
        text, _ = await c.senha('password6', 'abc123', 'another')
        self.assertIn('ERRO', text)
        await c.bye()
        c = await self.connect()
        text, _ = await c.identify('password6', 'abc123')
        self.assertIn('ERRO', text)
        await c.bye()
        c, _ = await self.login('password6', 'xyz789')
        await c.bye()

    async def test_07_news(self):
        c, _ = await self.login('news7')
        items = await c.send_news('4')
        self.assertEqual(len(items), 4)
        self.assertTrue(items[-1].startswith(b'PEDIDO DE COMPRA'))
        self.assertIn(b'news7', (await c.send_news('2'))[1])
        self.assertEqual(await c.send_news('9'), [b''])
        await c.bye()

    async def test_08_link_faults(self):
        c = await self.connect(corrupt_first_frame=True)
        text, _ = await c.identify('faults8', 'abc123')
        self.assertNotIn('ERRO', text)
        c.drop_first_ack = True
        self.assertEqual(len(await c.send_news('4')), 4)
        await c.bye()

    async def test_09_unconfirmed_redelivery(self):
        c, _ = await self.login('redelivery9')
        first = await c.send_mail_https()
        c.w.close()  # no later exchange carries the response acknowledgement
        await c.w.wait_closed()
        c, _ = await self.login('redelivery9')
        self.assertEqual(await c.send_mail_https(), first)
        await c.bye()
        c, _ = await self.login('redelivery9')
        self.assertEqual(await c.send_mail_https(), [b''])
        await c.bye()

    async def request(self, payload, headers=None):
        status, body = await asyncio.to_thread(http, self.url+'/v1/exchange', payload, None, headers)
        return status, json.loads(body)

    async def test_10_http(self):
        self.assertEqual(await asyncio.to_thread(http, self.url+'/v1/health'),
                         (200, b'{"ok":true,"service":"meganet","v":1}'))
        base = dict(v=1, state=None, acked=None, data='')
        status, result = await self.request(base)
        self.assertEqual(status, 200)
        self.assertEqual(base64.b64decode(result['data']), b'#bemvindo#\r#ready#\r')
        for update in [dict(state=result['state']+'x'),dict(v=2),dict(data='!'),dict(acked=-1)]:
            status, _ = await self.request({**base, **update})
            self.assertEqual(status, 400)
        self.assertEqual((await asyncio.to_thread(http,self.url+'/missing'))[0],404)
        self.assertEqual((await asyncio.to_thread(http,self.url+'/v1/exchange'))[0],405)
        req = urllib.request.Request(self.url+'/v1/exchange', b'{bad', {'Content-Type':'application/json'})
        with self.assertRaises(urllib.error.HTTPError) as e:
            await asyncio.to_thread(urllib.request.urlopen,req)
        self.assertEqual(e.exception.code,400)
        e.exception.close()

    async def wire(self, data='', state=None, acked=None):
        status, result = await self.request(dict(v=1, state=state, acked=acked,
                                                data=base64.b64encode(data.encode('latin-1')).decode()))
        self.assertEqual(status, 200, result)
        return result, base64.b64decode(result['data']).decode('latin-1')

    @staticmethod
    def state_body(result):
        token = result['state'].split('.')[0]
        return json.loads(base64.urlsafe_b64decode(token + '=' * (-len(token) % 4)))

    async def test_11_partial_lines_overflow_and_bye(self):
        r, _ = await self.wire('#id partial11 abc')
        self.assertEqual(self.state_body(r)['buf'], '#id partial11 abc')
        r, out = await self.wire('123 SSO#\r#send news 3#\r', r['state'])
        self.assertIn('criada agora', out)
        self.assertIn('#begin news 3#', out)
        r, out = await self.wire('#get mail#\r' + ('x'*2049), r['state'])
        self.assertEqual(self.state_body(r)['mode'], 'idle')
        self.assertEqual(self.state_body(r)['buf'], '')
        r, _ = await self.wire('#get cadastro#\r' + ('x'*2048+'\r')*9, r['state'])
        self.assertEqual(self.state_body(r)['mode'], 'idle')
        self.assertEqual(self.state_body(r)['lines'], [])
        r, out = await self.wire('#bye#\r#send news 4#\r', r['state'])
        self.assertTrue(r['hangup'])
        self.assertEqual(out, '')

    async def test_12_account_validation_and_limits(self):
        for name, password, expected in [('á','x','nome inválido'), ('Admin','x','reservado'),
                                          ('valid12','','senha inválida')]:
            _, out = await self.wire(f'#id {name} {password} SSO#\r')
            self.assertIn(expected, out)
        for i in range(5):
            _, out = await self.wire(f'#id quota12{i} abc123 SSO#\r')
            self.assertIn('criada agora', out)
        _, out = await self.wire('#id sixth12 abc123 SSO#\r')
        self.assertIn('muitas contas', out)
        _, out = await self.wire('#id QUOTA120 abc123 SSO#\r')
        self.assertIn('Bem-vindo de volta', out)

    async def test_13_text_matches_python_and_mail_limit(self):
        from meganet_server.text import encode_body
        r, _ = await self.wire('#id text13 abc123 SSO#\r#send mail#\r')
        cases = ['palavra '*40, 'x'*80, 'ação # [teste] ü ñ | {a}',
                 '  leading   spaces '+ 'word '*20, 'a'*34+' '+'b'*36,
                 'a'*35+' '+'b'*70, 'linha\n\nlinha final', '  a    b  ']
        upload = '#get mail#\r#begin mail#\r' + '#sep#\r'.join(
            f'To: text13\rSubject: caso {i}\r\r' + text.replace('\n','\r') + '\r'
            for i, text in enumerate(cases)) + '#end mail#\r'
        r, _ = await self.wire(upload, r['state'], r['response'])
        for start in (0,4):
            r, out = await self.wire('#send mail#\r', r['state'], r['response'])
            bodies = out.removeprefix('#begin mail#\r').removesuffix('#end mail#\r#ready#\r').split('#sep#\r')
            self.assertEqual(len(bodies),4)
            for i, body in enumerate(bodies, start):
                rendered = body.split('\r\r',1)[1]
                self.assertEqual(rendered.encode('latin-1'),encode_body(cases[i]))
                CheckedCartridge.screen(body.encode('latin-1'))

    async def test_14_send_quota_survives_delivery_and_mailbox_cap(self):
        r, _ = await self.wire('#id quota14 abc123 SSO#\r')
        # Seed mailbox capacity and rolling quota without sending 100 HTTP calls.
        await asyncio.to_thread(self.wrangler,'d1','execute','meganet','--local','--persist-to',
            self.storage.name,'--command',
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<99) "
            "INSERT INTO mails(to_user,from_name,subject,body,created_at) "
            "SELECT 'quota14','other','seed','body',0 FROM n;")
        r, out = await self.wire('#get mail#\r#begin mail#\rTo: quota14\rSubject: full\rbody\r#end mail#\r#send mail#\r',r['state'])
        self.assertIn('#begin mail#',out)
        # A full recipient produces a bounce to the sender, even when it is itself full.
        check = await asyncio.to_thread(self.wrangler,'d1','execute','meganet','--local','--persist-to',
            self.storage.name,'--command', "SELECT body FROM mails WHERE from_name='MAILER-DAEMON';")
        self.assertIn('caixa postal do destinat',check.stdout)
        # Four 5K bodies exceed the aggregate budget: select three, then the fourth.
        await asyncio.to_thread(self.wrangler,'d1','execute','meganet','--local','--persist-to',
            self.storage.name,'--command',
            "DELETE FROM mails; WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<4) "
            "INSERT INTO mails(to_user,from_name,subject,body,created_at) "
            "SELECT 'quota14','other','large',replace(hex(zeroblob(2500)),'0','x'),0 FROM n;")
        r, out = await self.wire('#send mail#\r',r['state'])
        self.assertEqual(out.count('#sep#'),2)
        self.assertLess(len(out),20000)
        r, out = await self.wire('#send mail#\r',r['state'],r['response'])
        self.assertEqual(out.count('#sep#'),0)
        self.assertIn('large',out)
        now = int(time.time()*1000)
        await asyncio.to_thread(self.wrangler,'d1','execute','meganet','--local','--persist-to',
            self.storage.name,'--command',
            "DELETE FROM mails; DELETE FROM mail_sends; "
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<50) "
            f"INSERT INTO mail_sends(from_name,created_at) SELECT 'quota14',{now} FROM n;")
        r, out = await self.wire('#get mail#\r#begin mail#\rTo: quota14\rSubject: blocked\rbody\r#end mail#\r#send mail#\r',r['state'],r['response'])
        self.assertIn('limite diário de 50 mensagens',out.replace('\r',' '))
        r, out = await self.wire('#get mail#\r#begin mail#\rTo: quota14\rSubject: still blocked\rbody\r#end mail#\r#send mail#\r',r['state'],r['response'])
        self.assertIn('limite diário de 50 mensagens',out.replace('\r',' '))


if __name__ == '__main__':
    unittest.main()
