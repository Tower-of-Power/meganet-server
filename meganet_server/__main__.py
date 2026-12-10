"""Run the Mega Net test server: python3 -m meganet_server [--host H] [--port P]."""

from __future__ import annotations

import argparse
import asyncio
import itertools
import logging

from .link import Conn
from .session import Mailbox, handle

DEFAULT_PORT = 1995


async def serve(host: str, port: int) -> None:
    mailbox = Mailbox()
    counter = itertools.count(1)

    async def on_connect(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        log = logging.getLogger("meganet.conn%d" % next(counter))
        log.info("connected from %s", peer)
        try:
            await handle(Conn(reader, writer, log), mailbox, log)
        finally:
            writer.close()
            log.info("closed")

    server = await asyncio.start_server(on_connect, host, port)
    for sock in server.sockets:
        logging.getLogger("meganet").info("listening on %s", sock.getsockname())
    async with server:
        await server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(prog="meganet_server", description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("-v", "--verbose", action="store_true", help="log stray bytes too")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    try:
        asyncio.run(serve(args.host, args.port))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
