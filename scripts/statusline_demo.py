#!/usr/bin/env python3
"""Render the versioned Vibe statusLine payload as a segmented footer document."""

from __future__ import annotations

import json
import sys
from typing import Any
from urllib.parse import quote

MAX_LINE_CHARS = 256
UPSTREAM_REPO = "https://github.com/mistralai/mistral-vibe"


def clip(text: str) -> str:
    """Keep one segment within the statusLine contract's per-line bound."""
    text = " ".join(text.splitlines())
    if len(text) <= MAX_LINE_CHARS:
        return text
    return text[: MAX_LINE_CHARS - 1] + "…"


def segment(
    text: str, style: str | None = None, link: str | None = None
) -> dict[str, str]:
    """One typed segment; absent style and link stay absent on the wire."""
    out = {"text": clip(text)}
    if style is not None:
        out["style"] = style
    if link is not None:
        out["link"] = link
    return out


def render(payload: dict[str, Any]) -> list[list[dict[str, str]]]:
    """Build the demo's repository line and model/context/cost line as segments."""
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

    branch_link = f"{UPSTREAM_REPO}/tree/{quote(branch, safe='')}"
    return [
        [
            segment(repo_name, "default"),
            segment(" · ", "muted"),
            segment(branch, "success", branch_link),
        ],
        [
            segment(model_text, "default"),
            segment(" · ", "muted"),
            segment(context_text, "info"),
            segment(" · ", "muted"),
            segment(cost_text, "accent"),
        ],
    ]


def main() -> None:
    """Read one payload from stdin and write one versioned JSON document."""
    payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        raise ValueError("statusLine payload must be a JSON object")
    document = {"version": 1, "lines": render(payload)}
    print(json.dumps(document))


if __name__ == "__main__":
    main()
