"""Generated sections in Markdown: only the text between a pair of markers is replaced."""

from __future__ import annotations


def begin(name: str) -> str:
    return f"<!-- BEGIN GENERATED:{name} -->"


def end(name: str) -> str:
    return f"<!-- END GENERATED:{name} -->"


def replace_section(text: str, name: str, body: str) -> str:
    """Put `body` between the markers called `name`; every byte outside them is kept."""
    b, e = begin(name), end(name)
    if text.count(b) != 1 or text.count(e) != 1:
        raise ValueError(f"section {name!r} needs exactly one {b} and one {e}")
    i, j = text.index(b), text.index(e)
    if j < i:
        raise ValueError(f"section {name!r}: the END marker comes before BEGIN")
    return f"{text[:i]}{b}\n{body.strip(chr(10))}\n{text[j:]}"
