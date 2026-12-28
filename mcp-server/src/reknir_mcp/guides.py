"""The guides in guides/*.md: how a common task is done for a Swedish company in Reknir.

Each file starts with a heading and one line that says when to use it.
"""

from __future__ import annotations

from functools import cache
from importlib.resources import files
from typing import Literal, get_args

Name = Literal["bokfor-kvitto", "leverantorsfaktura", "kundfaktura", "manadsavstamning", "momskontroll"]
NAMES: tuple[str, ...] = get_args(Name)


@cache
def text(name: str) -> str:
    return (files("reknir_mcp") / "guides" / f"{name}.md").read_text(encoding="utf-8")


def title(name: str) -> str:
    return text(name).splitlines()[0].removeprefix("# ")


def description(name: str) -> str:
    return text(name).splitlines()[2]


LISTING = " ".join(f"{name} = {title(name).lower()}." for name in NAMES)
