"""Method metadata built once at service registration time."""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Callable, get_type_hints

from pydantic import TypeAdapter

from korvo.validation.adapters import build_type_adapter


@dataclass(frozen=True, slots=True)
class ParameterDefinition:
    name: str
    annotation: Any
    adapter: TypeAdapter[Any] | None
    has_default: bool
    default: Any
    kind: inspect._ParameterKind


@dataclass(slots=True)
class MethodDefinition:
    """Registered RPC method with precomputed validation adapters."""

    service_name: str
    name: str
    qualified_name: str
    callable: Callable[..., Any]
    is_async: bool
    parameters: list[ParameterDefinition]
    return_annotation: Any
    return_adapter: TypeAdapter[Any] | None
    doc: str | None = None
    python_qualname: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def bind_and_validate(
        self,
        args: list[Any],
        kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        """Validate and map wire args/kwargs onto named parameters (excluding ``self``).

        Raises:
            TypeError: When args/kwargs do not match the signature.
            ValidationError: When a parameter fails Pydantic validation.
        """
        params = [
            inspect.Parameter(
                p.name,
                kind=p.kind,
                default=p.default if p.has_default else inspect.Parameter.empty,
                annotation=p.annotation,
            )
            for p in self.parameters
        ]
        signature = inspect.Signature(params)
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()

        validated: dict[str, Any] = {}
        for param in self.parameters:
            if param.name not in bound.arguments:
                continue
            value = bound.arguments[param.name]
            if param.adapter is None:
                validated[param.name] = value
                continue
            validated[param.name] = param.adapter.validate_python(value)
        return validated

    def call_arguments(
        self, validated: dict[str, Any]
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        """Split validated values into ``*args`` / ``**kwargs`` for the callable.

        Matches :attr:`inspect.BoundArguments.args` / ``kwargs``: positional and
        positional-or-keyword parameters are passed positionally (so ``*args``
        does not steal them), keyword-only as keywords; ``*`` / ``**`` expand.
        """
        args: list[Any] = []
        kwargs: dict[str, Any] = {}
        for param in self.parameters:
            if param.name not in validated:
                continue
            value = validated[param.name]
            if param.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            ):
                args.append(value)
            elif param.kind is inspect.Parameter.VAR_POSITIONAL:
                args.extend(value)
            elif param.kind is inspect.Parameter.KEYWORD_ONLY:
                kwargs[param.name] = value
            elif param.kind is inspect.Parameter.VAR_KEYWORD:
                kwargs.update(value)
        return tuple(args), kwargs

    def validate_return(self, value: Any) -> Any:
        """Validate a return value when a return adapter exists."""
        if self.return_adapter is None:
            return value
        return self.return_adapter.validate_python(value)


def build_method_definition(
    *,
    service_name: str,
    name: str,
    func: Callable[..., Any],
    owner: type | None = None,
) -> MethodDefinition:
    """Introspect *func* and build a :class:`MethodDefinition`."""
    hints = get_type_hints(func, include_extras=True)
    signature = inspect.signature(func)
    parameters: list[ParameterDefinition] = []

    for param_name, param in signature.parameters.items():
        if param_name == "self":
            continue
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            # Soft support: no adapter; values pass through after binding.
            parameters.append(
                ParameterDefinition(
                    name=param_name,
                    annotation=hints.get(param_name, param.annotation),
                    adapter=None,
                    has_default=False,
                    default=inspect.Parameter.empty,
                    kind=param.kind,
                )
            )
            continue
        annotation = hints.get(param_name, param.annotation)
        parameters.append(
            ParameterDefinition(
                name=param_name,
                annotation=annotation,
                adapter=build_type_adapter(annotation),
                has_default=param.default is not inspect.Parameter.empty,
                default=param.default,
                kind=param.kind,
            )
        )

    return_annotation = hints.get("return", signature.return_annotation)
    python_qualname = None
    if owner is not None:
        python_qualname = f"{owner.__module__}.{owner.__qualname__}.{name}"
    elif hasattr(func, "__qualname__"):
        python_qualname = f"{getattr(func, '__module__', '')}.{func.__qualname__}"

    return MethodDefinition(
        service_name=service_name,
        name=name,
        qualified_name=f"{service_name}.{name}",
        callable=func,
        is_async=inspect.iscoroutinefunction(func),
        parameters=parameters,
        return_annotation=return_annotation,
        return_adapter=build_type_adapter(return_annotation),
        doc=func.__doc__,
        python_qualname=python_qualname,
    )
