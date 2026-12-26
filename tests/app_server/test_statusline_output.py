from __future__ import annotations

import json
from typing import Any

import pytest

from vibe.app_server._statusline_output import (
    MAX_LINE_CHARS,
    MAX_LINES,
    MAX_LINK_CHARS,
    MAX_SEGMENTS_PER_LINE,
    parse_output,
)


def _document(lines: list[Any], version: Any = 1) -> str:
    return json.dumps({"version": version, "lines": lines})


def test_text_output_takes_the_legacy_path() -> None:
    render = parse_output("l1\nl2\n")
    assert render.lines == ["l1", "l2"]
    assert render.segments is None
    assert render.output_format == "text"
    assert render.parse_outcome == "text"
    assert render.truncated is False
    assert render.link_count == 0
    assert render.dropped_segment_count == 0


def test_valid_document_returns_segments_and_their_text_projection() -> None:
    render = parse_output(
        _document([
            [
                {"text": "mistral-vibe", "style": "default"},
                {"text": " · "},
                {
                    "text": "main",
                    "style": "success",
                    "link": "https://example.com/tree/main",
                },
            ],
            [{"text": "ctx ", "style": "muted"}, {"text": "82 %", "style": "warning"}],
        ])
    )
    assert render.output_format == "segments"
    assert render.parse_outcome == "segments"
    assert render.lines == ["mistral-vibe · main", "ctx 82 %"]
    assert render.segments is not None
    first = render.segments[0]
    assert [segment.text for segment in first] == ["mistral-vibe", " · ", "main"]
    assert first[0].style == "default"
    assert first[1].style is None
    assert first[2].style == "success"
    assert first[2].link == "https://example.com/tree/main"
    assert render.link_count == 1
    assert render.dropped_segment_count == 0
    assert render.truncated is False


@pytest.mark.parametrize("version", [None, True, 1.0, 2, "1"])
def test_missing_or_invalid_version_falls_back_to_text(version: Any) -> None:
    document: dict[str, Any] = {"lines": [[{"text": "x"}]]}
    if version is not None:
        document["version"] = version
    raw = json.dumps(document)
    render = parse_output(raw)
    assert render.segments is None
    assert render.output_format == "text"
    assert render.parse_outcome == "unknown_version"
    assert render.lines == [raw]


def test_malformed_json_falls_back_to_text() -> None:
    render = parse_output('{"version": 1, "lines": [[{"text": "x"}')
    assert render.parse_outcome == "malformed_json"
    assert render.segments is None
    assert render.output_format == "text"


def test_json_array_output_takes_the_text_path() -> None:
    # Only object-shaped output is a document candidate; anything else is
    # legacy text, even when it happens to be valid JSON.
    render = parse_output('[{"text": "x"}]')
    assert render.parse_outcome == "text"
    assert render.segments is None
    assert render.lines == ['[{"text": "x"}]']


def test_document_with_non_list_lines_falls_back_to_text() -> None:
    render = parse_output('{"version": 1, "lines": {"text": "x"}}')
    assert render.parse_outcome == "malformed_document"
    assert render.segments is None


def test_document_cut_by_the_byte_cap_falls_back_to_text() -> None:
    render = parse_output(_document([[{"text": "x" * 9000}]]))
    assert render.parse_outcome == "malformed_json"
    assert render.segments is None
    assert render.truncated is True


def test_unknown_style_is_dropped_and_text_kept() -> None:
    render = parse_output(_document([[{"text": "x", "style": "rainbow"}]]))
    assert render.segments is not None
    segment = render.segments[0][0]
    assert segment.text == "x"
    assert segment.style is None
    assert render.lines == ["x"]
    assert render.dropped_segment_count == 1


@pytest.mark.parametrize(
    "link",
    [
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://example.com/",
        "https://user@example.com/",
        "https://user:pw@example.com/",
        "https:///path",
        "https://example.com:abc/",
        "https://exa mple.com/",
        "https://example.com/" + "a" * MAX_LINK_CHARS,
        "https://example.com/\ninjected",
        "https://@example.com/",
        "https://evil.com\\@good.com/",
        "https://exa\\mple.com/",
        "https://example.com:0/",
    ],
)
def test_invalid_links_are_dropped_and_text_kept(link: str) -> None:
    render = parse_output(_document([[{"text": "x", "link": link}]]))
    assert render.segments is not None
    segment = render.segments[0][0]
    assert segment.text == "x"
    assert segment.link is None
    assert render.link_count == 0
    assert render.dropped_segment_count == 1


def test_https_link_with_port_query_and_fragment_is_kept() -> None:
    link = "https://example.com:8443/path?q=1#frag"
    render = parse_output(_document([[{"text": "x", "link": link}]]))
    assert render.segments is not None
    assert render.segments[0][0].link == link
    assert render.link_count == 1
    assert render.dropped_segment_count == 0


def test_percent_encoded_controls_pass_through_as_data() -> None:
    # Encoded controls stay encoded: validation and opening operate on the raw
    # string and no shell is involved, so they cannot inject anything.
    link = "https://example.com/%0d%0a%1b"
    render = parse_output(_document([[{"text": "x", "link": link}]]))
    assert render.segments is not None
    assert render.segments[0][0].link == link


def test_segment_text_flattens_tabs_and_line_boundaries_to_spaces() -> None:
    render = parse_output(_document([[{"text": "a\tb\nc\u2028d"}]]))
    assert render.segments is not None
    assert render.segments[0][0].text == "a b c d"


def test_segment_text_strips_ansi_control_sequences() -> None:
    render = parse_output(
        _document([[{"text": "x\x1b[31my\x1b]8;;https://ev.example\x07z"}]])
    )
    assert render.segments is not None
    assert render.segments[0][0].text == "xyz"


def test_malformed_segments_are_skipped_and_counted() -> None:
    render = parse_output(
        _document([["not-an-object", {"style": "muted"}, {"text": 42}, {"text": "ok"}]])
    )
    assert render.segments is not None
    assert [segment.text for segment in render.segments[0]] == ["ok"]
    assert render.dropped_segment_count == 3
    assert render.lines == ["ok"]


def test_empty_text_segments_are_skipped_without_counting() -> None:
    render = parse_output(_document([[{"text": ""}, {"text": "ok"}]]))
    assert render.segments is not None
    assert [segment.text for segment in render.segments[0]] == ["ok"]
    assert render.dropped_segment_count == 0


def test_line_count_bound_marks_truncated() -> None:
    render = parse_output(
        _document([[{"text": f"l{index}"}] for index in range(MAX_LINES + 2)])
    )
    assert render.segments is not None
    assert len(render.segments) == MAX_LINES
    assert render.truncated is True


def test_segments_per_line_bound_marks_truncated() -> None:
    line = [{"text": "x"} for _ in range(MAX_SEGMENTS_PER_LINE + 5)]
    render = parse_output(_document([line]))
    assert render.segments is not None
    assert len(render.segments[0]) == MAX_SEGMENTS_PER_LINE
    assert render.truncated is True


def test_character_budget_is_shared_by_projection_and_segments() -> None:
    render = parse_output(
        _document([[{"text": "a" * (MAX_LINE_CHARS + 40), "style": "warning"}]])
    )
    assert render.segments is not None
    kept = render.segments[0]
    assert len(kept) == 1
    assert len(kept[0].text) == MAX_LINE_CHARS
    assert kept[0].text.endswith("…")
    assert kept[0].style == "warning"
    assert render.lines == [kept[0].text]
    assert render.truncated is True


def test_projection_never_drifts_from_segments_across_lines() -> None:
    render = parse_output(
        _document([[{"text": "a" * 200}, {"text": "b" * 200}], [{"text": "short"}]])
    )
    assert render.segments is not None
    for line_segments, projection in zip(render.segments, render.lines, strict=True):
        assert projection == "".join(segment.text for segment in line_segments)
        assert len(projection) <= MAX_LINE_CHARS
    assert render.truncated is True


def test_non_list_lines_and_empty_lines_are_dropped_cleanly() -> None:
    render = parse_output(_document(["not-a-list", [{"text": 42}], [{"text": "kept"}]]))
    assert render.segments is not None
    assert len(render.segments) == 1
    assert render.lines == ["kept"]
    assert render.dropped_segment_count == 2


def test_document_with_only_empty_lines_renders_nothing() -> None:
    render = parse_output(_document([[], "junk"]))
    assert render.segments == []
    assert render.lines == []
    assert render.output_format == "segments"
    assert render.dropped_segment_count == 1
