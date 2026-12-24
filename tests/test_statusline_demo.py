from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from typing import Any

SCRIPT = Path(__file__).parents[1] / "scripts" / "statusline_demo.py"


def run_demo(payload: dict[str, Any]) -> list[str]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=True,
    )
    return result.stdout.splitlines()


def test_demo_prints_repo_then_model_context_and_cost() -> None:
    lines = run_demo({
        "version": 1,
        "repo": {"name": "mistral-vibe", "branch": "main"},
        "model": {"id": "mistral-large-4", "thinking": "high"},
        "context": {"tokens": 1234, "window": 1_000_000},
        "usage": {"tokensIn": 100, "tokensOut": 50, "costUsd": 0.0002},
    })

    assert lines == [
        "mistral-vibe · main",
        "mistral-large-4[high] · 1234/1000000 · $0.0002",
    ]


def test_demo_tolerates_missing_optional_payload_fields() -> None:
    assert run_demo({"version": 1}) == [
        "unknown-repo · unknown-branch",
        "unknown-model · 0/? · cost n/a",
    ]


def test_demo_bounds_each_of_its_two_lines() -> None:
    lines = run_demo({
        "version": 1,
        "repo": {"name": "r" * 400, "branch": "b" * 400},
        "model": {"id": "m" * 400, "thinking": "high"},
        "context": {"tokens": 1, "window": 2},
        "usage": {"costUsd": 0.0},
    })

    assert len(lines) == 2
    assert all(len(line) <= 256 for line in lines)
    assert all(line.endswith("…") for line in lines)


def test_demo_never_lets_payload_fields_inject_extra_lines() -> None:
    lines = run_demo({
        "version": 1,
        "repo": {"name": "repo\ninjected", "branch": "branch\r\ninjected"},
        "model": {"id": "model\ninjected", "thinking": "high\ninjected"},
    })

    assert lines == [
        "repo injected · branch injected",
        "model injected[high injected] · 0/? · cost n/a",
    ]
