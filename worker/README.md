# MEGA NET HTTPS Worker

A dependency-free Cloudflare Worker and D1 service for the Tec Toy Mega Net cartridge.
The emulator or Python bridge terminates host login, training, checksums and ACKs locally.
Only Latin-1 session bytes travel over HTTPS, base64 encoded in JSON.
The original Python TCP service remains a separate reference implementation.

## Local development

Requires Python 3.10+ and globally installed Wrangler 4.x; no npm install or build step.
From the repository root:

```sh
export XDG_CONFIG_HOME="$PWD/.work/xdg"
export WRANGLER_SEND_METRICS=false
cd worker
wrangler d1 migrations apply meganet --local --persist-to ../.work/d1
wrangler dev --persist-to ../.work/d1 --var STATE_KEY:test-key
```

In another terminal, from the repository root:

```sh
python3 -m meganet_server.bridge --url http://127.0.0.1:8787 --port 1995
```

`STATE_KEY` is a runtime secret used for HMAC-SHA256 signed session states. Use a long,
random secret in production. Changing it invalidates existing sessions. Never commit it.
Local `test-key` is only for development. Binding types in `env.d.ts` are generated with
`wrangler types --include-runtime false env.d.ts`; `src/secrets.d.ts` declares the secret.

## Tests

```sh
python3 -m unittest discover -s tests -t .
```

The fixture applies local migrations in a temporary directory, starts Wrangler on a free
port, drives the unchanged ROM oracle through an in-process bridge, and stops Wrangler
and removes its temporary storage. Each scenario clears its local test database.
An added `send_mail_https` oracle helper accepts the mandated empty-mail spelling
`#begin mail##end mail#`: the existing ROM token reader otherwise classifies that
combined token as `end` before `begin`. All original oracle methods remain unchanged.
Tests skip with a clear message if Wrangler is missing. `.work/xdg` is used for Wrangler
configuration and logs so no home-directory writes are required.

## API v1

- `GET /`: Portuguese service page.
- `GET /v1/health`: `{"ok":true,"service":"meganet","v":1}`.
- `POST /v1/exchange`: `{"v":1,"state":null,"acked":null,"data":""}` starts a session.
  Later calls send the previous signed `state`, base64 session bytes in `data`, and the
  latest response id whose nonempty output was completely ACKed, or `null`.
  Responses contain `state`, integer `response`, base64 `data`, and boolean `hangup`.

Only one request should be in flight per session. A later exchange carrying `acked`
deletes mails marked by that session and response. Closing immediately after a download
leaves mail queued for redelivery; this intentionally permits duplicates after dropped
connections. Retrying an HTTP request after an ambiguous failure can also repeat side
effects, such as a mail upload. State is authenticated, not encrypted: gateways must treat
it as sensitive and use HTTPS in production. Registration fields other than name and
password are never persisted to D1; temporary fields live in the signed session token.

Accounts are case-insensitive, names are restricted to ASCII, and mail is internal only.
News group 2 lists the latest 20 display names. All displayed text uses cartridge glyphs,
35-column wrapping and Latin-1 bytes. Four mails per download fit within a 20,000-byte
budget. The schema includes a small `mail_sends` sender/time ledger in addition to users
and mailboxes: deleting delivered mail must not reset the 50-per-day quota. Entries older
than 24 hours are pruned on uploads. Account creation is limited to five per IP per day.
Through a bridge, Cloudflare sees the bridge's IP, so that quota is shared by its clients.

## Deployment (operator steps; never part of tests)

From `worker/`, after signing in with Wrangler and ensuring the domain is in your account:

```sh
wrangler d1 create meganet
# Replace the placeholder database_id in wrangler.jsonc with the returned id.
wrangler d1 migrations apply meganet --remote
wrangler secret put STATE_KEY
wrangler deploy
```

The custom domain is `meganet.topemu.org`; D1 binding is `DB`. Observability is enabled.
No deployment, remote migration, secret write or account operation is required for local tests.
