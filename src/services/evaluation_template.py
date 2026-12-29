"""Render judge inputs without interpreting the templates' JSON examples as fields."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

_FIELD = re.compile(r"\{([a-zA-Z_]\w*)\}")
_FENCED = re.compile(r"```(?:json)?\s*\n(.*?)\n\s*```", re.IGNORECASE | re.DOTALL)


def judge_object(raw: str) -> dict[str, Any]:
    """Accept one JSON object, optionally wrapped in a single Markdown code fence."""
    fence = _FENCED.fullmatch(raw.strip())
    try:
        value = json.loads(fence[1] if fence else raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def render_evaluation_template(template: str, fields: Mapping[str, Any]) -> str:
    """Preserve custom format specifications and handle literal JSON in stock templates."""
    try:
        return template.format_map(fields)
    except (ValueError, KeyError):
        # The checked-in examples use unescaped JSON braces. A single substitution
        # pass also leaves placeholders in user-supplied comments untouched.
        return _FIELD.sub(lambda match: str(fields[match[1]]), template)
