"""Decode only known domain types; never import types from stored data."""

import json
from dataclasses import fields, is_dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum
from types import UnionType
from typing import Any, TypeVar, get_args, get_origin, get_type_hints

T = TypeVar("T")


def decode_value(kind: Any, value: Any) -> Any:
    if get_origin(kind) is UnionType:
        if value is None and type(None) in get_args(kind):
            return None
        types = [t for t in get_args(kind) if t is not type(None)]
        if len(types) == 1:
            return decode_value(types[0], value)
        raise TypeError("Unsupported union")
    if get_origin(kind) is tuple:
        return tuple(decode_value(get_args(kind)[0], item) for item in value)
    if kind is Decimal:
        return Decimal(value)
    if kind is datetime:
        return datetime.fromisoformat(value)
    if isinstance(kind, type) and issubclass(kind, Enum):
        return kind(value)
    if isinstance(kind, type) and is_dataclass(kind):
        hints = get_type_hints(kind)
        return kind(**{f.name: decode_value(hints[f.name], value[f.name]) for f in fields(kind)})
    if kind in (str, int, bool) and type(value) is kind:
        return value
    raise TypeError(f"Invalid stored type: {kind}")


def decode[T](kind: type[T], payload: str) -> T:
    result: T = decode_value(kind, json.loads(payload))
    return result
