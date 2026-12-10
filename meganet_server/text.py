"""Text rules of the Mega Net cartridge reader.

Source: knowledge/topics/meganet-tectoy-protocol.md in conversion-desk.

- The reader is 36 tiles wide and only CR ends a line; a 36th character followed by CR
  leaves a blank row, so every line is hard-wrapped at 35 characters.
- Bytes are ISO-8859-1. The tile table at ROM $17196 has glyphs for ASCII and the
  accented letters listed in ``SUPPORTED_HIGH``; '[', ']', '{', '|', '}' draw as blank.
- '#' can never appear inside a text body (it ends the body).
- Bytes below 0x0D are dropped by the cartridge, so only CR is used.
"""

from __future__ import annotations

import textwrap
import unicodedata

WIDTH = 35

# High Latin-1 bytes that have a glyph in the reader's tile table ($17196).
SUPPORTED_HIGH = frozenset(
    bytes.fromhex(
        "c0c1c2c3c4c5c6c7c8c9cacbcccdced3d4d5da"
        "e0e1e2e3e4e5e6e7e8e9eaebecedeef3f4f5fa"
    ).decode("latin-1")
)

# Printable ASCII that would be lost or break the protocol.
REPLACE = {"#": "*", "[": "(", "]": ")", "{": "(", "}": ")", "|": "!", "\t": " "}


def sanitize_char(ch: str) -> str:
    if ch in REPLACE:
        return REPLACE[ch]
    if " " <= ch <= "~" or ch in SUPPORTED_HIGH:
        return ch
    # Fall back to the unaccented letter (ü -> u, ñ -> n), else '?'.
    base = unicodedata.normalize("NFKD", ch)[:1]
    if base and (" " <= base <= "~"):
        return REPLACE.get(base, base)
    return "?"


def wrap(text: str, width: int = WIDTH) -> list[str]:
    """Hard-wrap ``text`` into lines of at most ``width`` characters.

    Existing line breaks are kept; blank lines survive; long words are split.
    """
    lines: list[str] = []
    for paragraph in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        paragraph = "".join(sanitize_char(c) for c in paragraph).rstrip()
        if not paragraph:
            lines.append("")
            continue
        lines.extend(
            textwrap.wrap(
                paragraph,
                width=width,
                break_long_words=True,
                break_on_hyphens=False,
                replace_whitespace=False,
                drop_whitespace=True,
            )
        )
    return lines


def encode_body(text: str) -> bytes:
    """Encode a text body: wrapped, CR-separated, Latin-1, no '#'."""
    data = "\r".join(wrap(text)).encode("latin-1")
    assert b"#" not in data
    return data


def decode(data: bytes) -> str:
    return data.decode("latin-1")
