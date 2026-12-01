"""The UNSET sentinel, in a module of its own so that both the resource
namespaces and :mod:`meshbook.vocab` can import it without a cycle."""
from __future__ import annotations


class _Unset:
    """Sentinel for "argument not passed" on update methods, where ``None``
    is a real value (it clears the field server-side)."""

    _instance: _Unset | None = None

    def __new__(cls) -> _Unset:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "UNSET"

    def __bool__(self) -> bool:
        return False


#: Default for every update-method argument: "leave this field alone".
UNSET: _Unset = _Unset()

__all__ = ["UNSET", "_Unset"]
