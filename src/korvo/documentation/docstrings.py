"""Docstrings as documentation, following FastAPI's conventions."""

from __future__ import annotations

import inspect
from typing import Any


def clean_docstring(doc: str | None) -> str | None:
    """Unindent *doc* and drop everything after a form feed (``\\f``)."""
    if not doc:
        return None
    return inspect.cleandoc(doc.split("\f")[0]).strip() or None


def first_line(doc: str | None) -> str | None:
    """The summary shown while a section is collapsed, without Markdown marks."""
    if not doc:
        return None
    line = doc.splitlines()[0].strip()
    markdown = _markdown_or_none()
    if markdown is None:
        return line
    (inline,) = markdown.parseInline(line)
    return "".join(token.content for token in inline.children)


def markdown_to_html(text: str | None) -> str:
    """Render Markdown for the Docs UI.

    Requires the optional ``docs`` extra: ``pip install korvo[docs]``.
    """
    if not text:
        return ""
    return _require_markdown().render(text)


def _markdown_or_none() -> Any | None:
    try:
        return _require_markdown()
    except ImportError:
        return None


def _require_markdown() -> Any:
    global _MARKDOWN
    if _MARKDOWN is not None:
        return _MARKDOWN
    try:
        from markdown_it import MarkdownIt
    except ImportError as exc:
        raise ImportError(
            "Docs HTML rendering requires markdown-it-py. "
            "Install it with: pip install korvo[docs]"
        ) from exc
    # Raw HTML is shown as text, and links such as ``javascript:`` are not made.
    _MARKDOWN = MarkdownIt("commonmark", {"html": False}).enable("table")
    return _MARKDOWN


_MARKDOWN: Any | None = None
