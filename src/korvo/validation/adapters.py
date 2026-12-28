"""Helpers for building Pydantic TypeAdapters from method signatures."""

from __future__ import annotations

import inspect
from typing import Any, get_args, get_origin

from pydantic import TypeAdapter


def build_type_adapter(annotation: Any) -> TypeAdapter[Any] | None:
    """Return a ``TypeAdapter`` for *annotation*, or ``None`` when untyped."""
    if annotation is inspect.Parameter.empty or annotation is None:
        return None
    if annotation is Any:
        return None
    origin = get_origin(annotation)
    if origin is None and annotation in (inspect.Signature.empty,):
        return None
    return TypeAdapter(annotation)


def is_pydantic_model_type(annotation: Any) -> bool:
    """Best-effort check whether *annotation* looks like a Pydantic model class."""
    if annotation is inspect.Parameter.empty or annotation is None:
        return False
    origin = get_origin(annotation)
    if origin is not None:
        args = get_args(annotation)
        return any(is_pydantic_model_type(a) for a in args)
    return bool(getattr(annotation, "model_fields", None) is not None)
