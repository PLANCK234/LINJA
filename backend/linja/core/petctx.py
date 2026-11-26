"""Which pet is meant right now (ARCHITECTURE §13.1 五只桌宠). Every connection has an SQL
function ``cur_pet()`` that reads it, so that the growth code can say ``pet = cur_pet()``
without passing the pet through every statement."""

from __future__ import annotations

from contextvars import ContextVar

PETS = ("berry", "tide", "cream", "clock", "cube")
DEFAULT = "berry"

current: ContextVar[str | None] = ContextVar("linja_pet", default=None)


def name() -> str:
    return current.get() or DEFAULT
