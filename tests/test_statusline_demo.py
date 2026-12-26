from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from typing import Any

SCRIPT = Path(__file__).parents[1] / "scripts" / "statusline_demo.py"


def run_demo(payload: dict[str, Any]) -> dict[str, Any]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(result.stdout)


def projection(document: dict[str, Any]) -> list[str]:
    return ["".join(segment["text"] for segment in line) for line in document["lines"]]


def test_demo_prints_a_versioned_segment_document() -> None:
    document = run_demo({
        "version": 1,
        "repo": {"name": "mistral-vibe", "branch": "main"},
        "model": {"id": "mistral-large-4", "thinking": "high"},
        "context": {"tokens": 1234, "window": 1_000_000},
        "usage": {"tokensIn": 100, "tokensOut": 50, "costUsd": 0.0002},
    })

    assert document["version"] == 1
    assert projection(document) == [
        "mistral-vibe · main",
        "mistral-large-4[high] · 1234/1000000 · $0.0002",
    ]
    first = document["lines"][0]
    assert [segment["style"] for segment in first] == ["default", "muted", "success"]
    assert first[2]["link"] == "https://github.com/mistralai/mistral-vibe/tree/main"
    styles = {segment.get("style") for line in document["lines"] for segment in line}
    assert {"default", "muted", "success", "info", "accent"} <= styles


def test_demo_tolerates_missing_optional_payload_fields() -> None:
    document = run_demo({"version": 1})
    assert projection(document) == [
        "unknown-repo · unknown-branch",
        "unknown-model · 0/? · cost n/a",
    ]
    link = document["lines"][0][2]["link"]
    assert link.startswith("https://github.com/mistralai/mistral-vibe/tree/")


def test_demo_bounds_each_segment_text() -> None:
    document = run_demo({
        "version": 1,
        "repo": {"name": "r" * 400, "branch": "b" * 400},
        "model": {"id": "m" * 400, "thinking": "high"},
        "context": {"tokens": 1, "window": 2},
        "usage": {"costUsd": 0.0},
    })

    assert len(document["lines"]) == 2
    segments = [segment for line in document["lines"] for segment in line]
    assert all(len(segment["text"]) <= 256 for segment in segments)
    assert any(segment["text"].endswith("…") for segment in segments)


def test_demo_never_lets_payload_fields_inject_extra_lines() -> None:
    document = run_demo({
        "version": 1,
        "repo": {"name": "repo\ninjected", "branch": "branch\r\ninjected"},
        "model": {"id": "model\ninjected", "thinking": "high\ninjected"},
    })

    assert projection(document) == [
        "repo injected · branch injected",
        "model injected[high injected] · 0/? · cost n/a",
    ]
    assert len(document["lines"]) == 2
