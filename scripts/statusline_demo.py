#!/usr/bin/env python3
"""Render the versioned Vibe statusLine payload as two bounded footer lines."""

from __future__ import annotations

import json
import sys
from typing import Any

MAX_LINE_CHARS = 256


def clip(text: str) -> str:
    """Keep one physical line within the statusLine contract's per-line bound."""
    text = " ".join(text.splitlines())
    if len(text) <= MAX_LINE_CHARS:
        return text
    return text[: MAX_LINE_CHARS - 1] + "…"


def render(payload: dict[str, Any]) -> tuple[str, str]:
    """Build the demo's repository line and model/context/cost line."""
    repo = payload.get("repo") or {}
    model = payload.get("model") or {}
    context = payload.get("context") or {}
    usage = payload.get("usage") or {}

    repo_name = str(repo.get("name") or "unknown-repo")
    branch = str(repo.get("branch") or "unknown-branch")
    model_id = str(model.get("id") or "unknown-model")
    thinking = model.get("thinking")
    model_text = f"{model_id}[{thinking}]" if thinking else model_id
    tokens = context.get("tokens", 0)
    window = context.get("window")
    context_text = f"{tokens}/{window if window is not None else '?'}"
    cost = usage.get("costUsd")
    cost_text = f"${cost:.4f}" if isinstance(cost, (int, float)) else "cost n/a"
    return (
        clip(f"{repo_name} · {branch}"),
        clip(f"{model_text} · {context_text} · {cost_text}"),
    )


def main() -> None:
    """Read one payload from stdin and write exactly two lines to stdout."""
    payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        raise ValueError("statusLine payload must be a JSON object")
    for line in render(payload):
        print(line)


if __name__ == "__main__":
    main()
