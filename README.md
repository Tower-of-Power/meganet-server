# meganet-server

Test server for the Tec Toy **Mega Net** cartridge (Brazil, 1995). An emulator that emulates the
cartridge's modem connects here over TCP when the cartridge dials (`ATD…`). From then on the
server speaks exactly what the cartridge expects. There is no SMTP, POP or Internet: mail is
internal only.

Protocol reference (everything here follows it): `conversion-desk`
`knowledge/topics/meganet-tectoy-protocol.md`.

## HTTPS service and TCP bridge

The production service lives in `worker/`: a dependency-free Cloudflare Worker with D1
accounts, internal mail, news, PBKDF2 passwords and signed session state. See
[worker/README.md](worker/README.md) for local setup, API details and deployment steps.
The Python server below remains the hard-coded reference service.

An emulator can keep its existing TCP modem connection by dialing the bridge:

```sh
python3 -m meganet_server.bridge --url https://meganet.topemu.org --port 1995
```

For local development, start Wrangler as described in the Worker README and use
`--url http://127.0.0.1:8787`. The bridge handles login, training and the full-duplex framed
link locally; only session payloads go over HTTPS. It uses Python's standard library.

Run all reference and Worker integration tests from this repository:

```sh
python3 -m unittest discover -s tests -t .
```

Worker tests require globally installed Wrangler 4.x. They use local D1 only, start and
stop their own Worker and bridge, and write Wrangler configuration/logs under `.work/`.
Without Wrangler, the Worker module is skipped with an explicit reason.

## Request (2026-12-10)

> faça uma api simples, por enquanto só com o conteúdo hardcoded mesmo. depois eu pego o
> emulador pra emular o modem e fazer a chamada pra sua api, dai a gente testa o retorno, ve
> como monta na tela, e depois cria a parte dinamica em si

## Run

```sh
python3 -m meganet_server                 # listens on 0.0.0.0:1995
python3 -m meganet_server --port 1995 -v  # -v also logs stray bytes
python3 -m unittest -v                    # tests
```

Python 3.10+, standard library only. Every frame and line in both directions is logged
(`C>` from the cartridge, `S>` from the server). The log is the first place to look when the
screen does not do what you expect.

## What the emulator has to do

The cartridge drives an 8250-type UART at `$200001`–`$20000D` (odd bytes). Minimal model:

- read `$20000B` (LSR): `$60`, or `$61` when a received byte is waiting;
- read `$200001`: pop the next received byte. Write `$200001`: pass the byte to the modem;
- other registers: writes ignored, reads 0. No interrupt, no DTR handling.

The "modem" only answers what the cartridge waits for:

```
command mode: echo every byte (including CR); on CR:
    line starts with ATD -> answer "1\r", open TCP to this server, go online
    any other line        -> answer "0\r"
online:       pass bytes both ways; "+++" from the cartridge -> command mode
              (the ATH0 that follows closes the TCP connection)
```

Put "1\r" in the receive queue **before** any byte from the server. The cartridge reads the
result digit first, then starts waiting for `login:`.

## What the reference Python server does

| step | detail |
|---|---|
| host login | `login:` → `meganet`, `Password:` → `guerta` |
| handshake | `MAURICIO` → ACK, DLE/NUL training → ACK |
| link | frames `02 LEN SEQ data sum 03`, stop-and-wait, checksum byte order reversed per direction |
| `#id` | any user is accepted except `erro`, which gets an `ERRO` reply to exercise the error screen; everyone gets `#abril#` |
| `#senha` | always succeeds, except for user `erro` |
| cadastro | refuses existing names (`tectoy`, `sega`, `admin`) and access codes that fail the cartridge's checksum |
| `#get mail#` | stores the mails in memory. `sugestoes@`, `abril@` and `shopping@` go to a special box |
| `#send mail#` | queued mails for the user (max 4 per connection), topped up with 2 fixed test mails |
| `#send news N#` | fixed items for groups 1–4. Group 4 slot 4 is the purchase-order form |

All text is hard-wrapped at 35 columns, encoded as ISO-8859-1, and `#` is replaced (see `text.py`).
The content lives in `meganet_server/content.py`.

## Layout

| file | role |
|---|---|
| `meganet_server/link.py` | TCP byte stream and the framed link layer |
| `meganet_server/session.py` | login, handshake and the `#…#` commands |
| `meganet_server/content.py` | hard-coded content and limits |
| `meganet_server/text.py` | the cartridge reader's text rules |
| `worker/` | HTTPS session service and D1 migrations |
| `meganet_server/bridge.py` | TCP modem gateway to the HTTPS service |
| `tests/test_worker.py` | local Worker and bridge integration tests |
| `tests/cartridge.py` | the client written from the cartridge disassembly, used as the test oracle |
