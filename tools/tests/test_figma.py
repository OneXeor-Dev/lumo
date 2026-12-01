"""Tests for lumo.figma — Figma API client + diff against lumo-audit.

We never call the real Figma API in tests:
  - URL parsing, alias resolution, mode selection, and diff math are
    pure functions; they're exercised against in-memory dicts.
  - The HTTP layer is tested via an httpx.MockTransport that returns
    fixture JSON without touching the network. CI without FIGMA_TOKEN
    still gets full coverage.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from lumo.figma.core import (
    FigmaApiError,
    FigmaToken,
    FigmaTokens,
    _parse_tokens_payload,
    diff_against_audit,
    fetch_tokens,
    parse_figma_url,
)


# ============================================================================
# URL parsing
# ============================================================================


@pytest.mark.parametrize(
    "url, expected_file_key, expected_node_id",
    [
        ("https://www.figma.com/design/ABC123/My-File?node-id=12-34", "ABC123", "12:34"),
        ("https://www.figma.com/file/ABC123/My-File", "ABC123", None),
        ("https://www.figma.com/proto/ABC123/X?node-id=5-7&t=foo", "ABC123", "5:7"),
        ("https://www.figma.com/board/XYZ/Whiteboard", "XYZ", None),
        ("https://example.com/not-figma", None, None),
        ("https://www.figma.com/design/ABC/My?node-id=12%3A34", "ABC", "12:34"),
    ],
)
def test_parse_figma_url_extracts_known_shapes(
    url: str, expected_file_key: str | None, expected_node_id: str | None
) -> None:
    parsed = parse_figma_url(url)
    assert parsed.file_key == expected_file_key
    assert parsed.node_id == expected_node_id


# ============================================================================
# Token payload parsing (pure)
# ============================================================================


def _make_payload(
    variables: dict[str, dict[str, Any]],
    collections: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    return {"meta": {"variables": variables, "variableCollections": collections}}


def test_parse_payload_extracts_color_and_float_tokens() -> None:
    payload = _make_payload(
        variables={
            "1:1": {
                "name": "color/primary",
                "resolvedType": "COLOR",
                "variableCollectionId": "C1",
                "valuesByMode": {"M_LIGHT": {"r": 0.231, "g": 0.510, "b": 0.965, "a": 1.0}},
            },
            "1:2": {
                "name": "spacing/lg",
                "resolvedType": "FLOAT",
                "variableCollectionId": "C2",
                "valuesByMode": {"M_DEFAULT": 24.0},
            },
        },
        collections={
            "C1": {"name": "Brand", "defaultModeId": "M_LIGHT", "modes": [{"modeId": "M_LIGHT", "name": "Light"}]},
            "C2": {"name": "Spacing", "defaultModeId": "M_DEFAULT", "modes": [{"modeId": "M_DEFAULT", "name": "default"}]},
        },
    )
    tokens = _parse_tokens_payload("FILE", payload, mode_name=None)
    assert len(tokens.colors) == 1
    assert tokens.colors[0].name == "color/primary"
    assert tokens.colors[0].value_canonical == "#3B82F6"
    assert tokens.colors[0].mode_name == "Light"
    assert len(tokens.floats) == 1
    assert tokens.floats[0].name == "spacing/lg"
    assert tokens.floats[0].value_canonical == 24.0


def test_parse_payload_resolves_alias_chain() -> None:
    # spacing/lg → spacing/base → 8.0
    payload = _make_payload(
        variables={
            "lg": {
                "name": "spacing/lg",
                "resolvedType": "FLOAT",
                "variableCollectionId": "C",
                "valuesByMode": {"M": {"type": "VARIABLE_ALIAS", "id": "base"}},
            },
            "base": {
                "name": "spacing/base",
                "resolvedType": "FLOAT",
                "variableCollectionId": "C",
                "valuesByMode": {"M": 8.0},
            },
        },
        collections={"C": {"name": "S", "defaultModeId": "M", "modes": [{"modeId": "M", "name": "default"}]}},
    )
    tokens = _parse_tokens_payload("F", payload, mode_name=None)
    lg = next(t for t in tokens.floats if t.name == "spacing/lg")
    assert lg.value_canonical == 8.0
    assert lg.is_alias_resolved is True


def test_parse_payload_handles_alias_cycle_gracefully() -> None:
    # A → B → A: must not infinite-loop, must return without producing
    # a corrupted token.
    payload = _make_payload(
        variables={
            "A": {
                "name": "a",
                "resolvedType": "FLOAT",
                "variableCollectionId": "C",
                "valuesByMode": {"M": {"type": "VARIABLE_ALIAS", "id": "B"}},
            },
            "B": {
                "name": "b",
                "resolvedType": "FLOAT",
                "variableCollectionId": "C",
                "valuesByMode": {"M": {"type": "VARIABLE_ALIAS", "id": "A"}},
            },
        },
        collections={"C": {"name": "C", "defaultModeId": "M", "modes": [{"modeId": "M", "name": "default"}]}},
    )
    tokens = _parse_tokens_payload("F", payload, mode_name=None)
    # Both end up unresolved (raw is None); neither appears as a usable
    # token.
    assert tokens.floats == ()


def test_parse_payload_selects_named_mode_when_present() -> None:
    payload = _make_payload(
        variables={
            "1": {
                "name": "color/bg",
                "resolvedType": "COLOR",
                "variableCollectionId": "C",
                "valuesByMode": {
                    "L": {"r": 1.0, "g": 1.0, "b": 1.0},
                    "D": {"r": 0.0, "g": 0.0, "b": 0.0},
                },
            },
        },
        collections={
            "C": {
                "name": "Theme",
                "defaultModeId": "L",
                "modes": [
                    {"modeId": "L", "name": "Light"},
                    {"modeId": "D", "name": "Dark"},
                ],
            }
        },
    )
    light = _parse_tokens_payload("F", payload, mode_name=None)
    assert light.colors[0].value_canonical == "#FFFFFF"
    assert light.mode_label == "Light"

    dark = _parse_tokens_payload("F", payload, mode_name="Dark")
    assert dark.colors[0].value_canonical == "#000000"
    assert dark.mode_label == "Dark"


def test_parse_payload_skips_unknown_types() -> None:
    # `resolvedType` outside our four supported types is dropped silently.
    payload = _make_payload(
        variables={
            "1": {
                "name": "weird",
                "resolvedType": "VECTOR",
                "variableCollectionId": "C",
                "valuesByMode": {"M": "anything"},
            },
        },
        collections={"C": {"name": "X", "defaultModeId": "M", "modes": [{"modeId": "M", "name": "default"}]}},
    )
    tokens = _parse_tokens_payload("F", payload, mode_name=None)
    assert tokens.colors == ()
    assert tokens.floats == ()


# ============================================================================
# fetch_tokens via httpx.MockTransport
# ============================================================================


def _mock_transport(payload: dict[str, Any], expected_token: str = "tok") -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("X-Figma-Token") == expected_token
        assert request.url.host == "api.figma.com"
        return httpx.Response(200, json=payload)

    return httpx.MockTransport(handler)


def test_fetch_tokens_passes_token_header_and_parses_response(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _make_payload(
        variables={
            "1": {
                "name": "spacing/md",
                "resolvedType": "FLOAT",
                "variableCollectionId": "C",
                "valuesByMode": {"M": 16.0},
            }
        },
        collections={"C": {"name": "S", "defaultModeId": "M", "modes": [{"modeId": "M", "name": "default"}]}},
    )
    client = httpx.Client(transport=_mock_transport(payload, expected_token="figd_abc"))
    tokens = fetch_tokens("FILE", token="figd_abc", http_client=client)
    client.close()
    assert isinstance(tokens, FigmaTokens)
    assert len(tokens.floats) == 1
    assert tokens.floats[0].value_canonical == 16.0


def test_fetch_tokens_raises_on_4xx() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"err": "forbidden"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(FigmaApiError) as exc_info:
        fetch_tokens("FILE", token="bad", http_client=client)
    client.close()
    assert exc_info.value.status == 403


def test_fetch_tokens_falls_back_to_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _make_payload({}, {})
    monkeypatch.setenv("FIGMA_TOKEN", "figd_env")
    client = httpx.Client(transport=_mock_transport(payload, expected_token="figd_env"))
    fetch_tokens("FILE", token=None, http_client=client)
    client.close()


def test_fetch_tokens_raises_when_env_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FIGMA_TOKEN", raising=False)
    with pytest.raises(FigmaApiError) as exc_info:
        fetch_tokens("FILE")
    assert exc_info.value.status == 401


# ============================================================================
# diff_against_audit
# ============================================================================


def _audit_payload(
    padding: list[tuple[float, int]] | None = None,
    radius: list[tuple[float, int]] | None = None,
    colors: list[tuple[str, int]] | None = None,
) -> dict[str, Any]:
    """Build a synthetic lumo-audit --json payload for diff tests."""
    observations: list[dict[str, Any]] = []
    if padding:
        observations.append({
            "kind": "padding",
            "total_literals": sum(c for _, c in padding),
            "values_by_frequency": [{"value": v, "count": c} for v, c in padding],
        })
    if radius:
        observations.append({
            "kind": "radius",
            "total_literals": sum(c for _, c in radius),
            "values_by_frequency": [{"value": v, "count": c} for v, c in radius],
        })
    findings: list[dict[str, Any]] = []
    for hex_val, count in (colors or []):
        for _ in range(count):
            findings.append({
                "check": "hardcoded_color",
                "metric": {"hex": hex_val},
            })
    return {"scale_observations": observations, "findings": findings}


def _figma_with(
    *,
    colors: list[tuple[str, str]] = (),
    floats: list[tuple[str, float]] = (),
) -> FigmaTokens:
    color_tokens = tuple(
        FigmaToken(
            id=f"c{i}", name=name, type="COLOR", collection="X",
            mode_name="default", value=hex_val, value_canonical=hex_val,
            is_alias_resolved=True,
        )
        for i, (name, hex_val) in enumerate(colors)
    )
    float_tokens = tuple(
        FigmaToken(
            id=f"f{i}", name=name, type="FLOAT", collection="X",
            mode_name="default", value=val, value_canonical=val,
            is_alias_resolved=True,
        )
        for i, (name, val) in enumerate(floats)
    )
    return FigmaTokens(
        file_key="F",
        mode_label="default",
        colors=color_tokens,
        floats=float_tokens,
    )


def test_diff_matches_float_token_by_value() -> None:
    figma = _figma_with(floats=[("spacing/lg", 24.0)])
    audit = _audit_payload(padding=[(24.0, 5), (16.0, 10)])
    report = diff_against_audit(figma, audit)
    assert report.summary_counts["matched"] == 1
    assert report.matched[0].token.name == "spacing/lg"
    assert report.matched[0].code_occurrences == 5
    assert report.matched[0].code_kind == "padding"


def test_diff_flags_unused_token() -> None:
    # 99 is declared in Figma, never used in code → unused_in_code.
    figma = _figma_with(floats=[("spacing/never", 99.0)])
    audit = _audit_payload(padding=[(16.0, 5)])
    report = diff_against_audit(figma, audit)
    assert report.summary_counts["unused_in_code"] == 1
    assert report.unused_in_code[0].token.name == "spacing/never"


def test_diff_flags_missing_from_figma_when_above_threshold() -> None:
    figma = _figma_with(floats=[("spacing/lg", 24.0)])
    audit = _audit_payload(padding=[(24.0, 5), (13.0, 7)])
    report = diff_against_audit(figma, audit, missing_threshold=3)
    missing_values = [m.value for m in report.missing_from_figma]
    assert 13.0 in missing_values
    assert 24.0 not in missing_values  # matched, not missing


def test_diff_ignores_missing_below_threshold() -> None:
    # 13.0 only used twice, threshold is 3 → not flagged as missing.
    figma = _figma_with(floats=[("spacing/lg", 24.0)])
    audit = _audit_payload(padding=[(24.0, 5), (13.0, 2)])
    report = diff_against_audit(figma, audit, missing_threshold=3)
    assert report.missing_from_figma == ()


def test_diff_matches_color_by_normalised_hex() -> None:
    figma = _figma_with(colors=[("color/primary", "#3B82F6")])
    # Audit emits lowercase hex; diff must normalise to upper before comparing.
    audit = _audit_payload(colors=[("#3b82f6", 4)])
    report = diff_against_audit(figma, audit, missing_threshold=99)
    assert report.summary_counts["matched"] == 1
    assert report.matched[0].code_occurrences == 4
    assert report.matched[0].code_kind == "color"


def test_diff_color_not_in_figma_is_flagged_missing() -> None:
    figma = _figma_with(colors=[("color/primary", "#3B82F6")])
    audit = _audit_payload(colors=[("#AA0000", 5)])
    report = diff_against_audit(figma, audit, missing_threshold=3)
    assert report.summary_counts["unused_in_code"] == 1
    assert any(m.value == "#AA0000" for m in report.missing_from_figma)


def test_diff_empty_inputs_produce_empty_report() -> None:
    report = diff_against_audit(_figma_with(), _audit_payload())
    assert report.summary_counts == {
        "matched": 0,
        "unused_in_code": 0,
        "missing_from_figma": 0,
    }


# ============================================================================
# Figma layout render (0.2.0)
# ============================================================================

from lumo.figma.core import (  # noqa: E402
    _parse_node_layout_payload,
    fetch_node_layout,
)


def _figma_nodes_payload(
    node_id: str,
    *,
    frame_w: float = 411,
    frame_h: float = 891,
    children: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a minimal Figma /v1/files/.../nodes response."""
    return {
        "nodes": {
            node_id: {
                "document": {
                    "id": node_id,
                    "name": "Login Screen",
                    "type": "FRAME",
                    "absoluteBoundingBox": {"x": 0, "y": 0, "width": frame_w, "height": frame_h},
                    "children": children or [],
                }
            }
        }
    }


def test_render_emits_measured_source_on_every_element() -> None:
    payload = _figma_nodes_payload(
        "1:23",
        children=[
            {"id": "1:24", "name": "Title", "type": "TEXT",
             "absoluteBoundingBox": {"x": 24, "y": 80, "width": 363, "height": 32}},
        ],
    )
    report = _parse_node_layout_payload(payload, "1:23", unit="dp")
    assert all(e.source == "measured" for e in report.elements)


def test_render_coordinates_are_relative_to_root_frame() -> None:
    payload = _figma_nodes_payload(
        "1:23",
        children=[
            {"id": "1:24", "name": "Title", "type": "TEXT",
             "absoluteBoundingBox": {"x": 24, "y": 80, "width": 363, "height": 32}},
        ],
    )
    # Root frame is at (0,0) — child should keep its 24/80.
    report = _parse_node_layout_payload(payload, "1:23", unit="dp")
    title = report.elements[0]
    assert title.x == 24.0
    assert title.y == 80.0


def test_render_translates_when_root_is_not_at_origin() -> None:
    # Figma artboards can sit anywhere on the canvas — child coords
    # are still in global space and must be normalised.
    payload = {
        "nodes": {"5:1": {"document": {
            "id": "5:1", "name": "Frame", "type": "FRAME",
            "absoluteBoundingBox": {"x": 500, "y": 200, "width": 360, "height": 800},
            "children": [
                {"id": "5:2", "name": "btn_continue", "type": "INSTANCE",
                 "absoluteBoundingBox": {"x": 516, "y": 280, "width": 328, "height": 56}},
            ],
        }}}
    }
    report = _parse_node_layout_payload(payload, "5:1", unit="dp")
    btn = report.elements[0]
    # 516 - 500 = 16, 280 - 200 = 80
    assert btn.x == 16.0
    assert btn.y == 80.0


def test_render_role_heuristic_button() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "btn_continue", "type": "INSTANCE",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 100, "height": 56}},
    ])
    e = _parse_node_layout_payload(payload, "1:23", unit="dp").elements[0]
    assert e.role == "primary_action"


def test_render_role_heuristic_text() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Welcome", "type": "TEXT",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 100, "height": 24}},
    ])
    e = _parse_node_layout_payload(payload, "1:23", unit="dp").elements[0]
    assert e.role == "text"


def test_render_role_heuristic_icon_square_vector() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "chevron", "type": "VECTOR",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 24, "height": 24}},
    ])
    e = _parse_node_layout_payload(payload, "1:23", unit="dp").elements[0]
    assert e.role == "icon"


def test_render_role_heuristic_input_prefix() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "input_email", "type": "FRAME",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 343, "height": 48}},
    ])
    e = _parse_node_layout_payload(payload, "1:23", unit="dp").elements[0]
    assert e.role == "input"


def test_render_role_heuristic_decorative_fallback() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "background_blob", "type": "GROUP",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 200, "height": 200}},
    ])
    e = _parse_node_layout_payload(payload, "1:23", unit="dp").elements[0]
    assert e.role == "decorative"


def test_render_sanitises_layer_name_to_element_id() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Btn / Continue", "type": "INSTANCE",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 100, "height": 56}},
    ])
    e = _parse_node_layout_payload(payload, "1:23", unit="dp").elements[0]
    assert e.id == "btn_continue"


def test_render_id_collisions_get_suffix() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Item", "type": "FRAME",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 100, "height": 56}},
        {"id": "1:25", "name": "Item", "type": "FRAME",
         "absoluteBoundingBox": {"x": 0, "y": 60, "width": 100, "height": 56}},
    ])
    report = _parse_node_layout_payload(payload, "1:23", unit="dp")
    ids = [e.id for e in report.elements]
    assert ids[0] == "item"
    assert ids[1] == "item_2"


def test_render_skips_hidden_layers() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Visible", "type": "TEXT", "visible": True,
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 100, "height": 20}},
        {"id": "1:25", "name": "Hidden", "type": "TEXT", "visible": False,
         "absoluteBoundingBox": {"x": 0, "y": 30, "width": 100, "height": 20}},
    ])
    report = _parse_node_layout_payload(payload, "1:23", unit="dp")
    ids = {e.id for e in report.elements}
    assert "visible" in ids
    assert "hidden" not in ids


def test_render_skips_nodes_with_null_bbox() -> None:
    # Auto-layout placeholders before Figma measures them have null bbox.
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "ok", "type": "TEXT",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 100, "height": 20}},
        {"id": "1:25", "name": "skipme", "type": "FRAME",
         "absoluteBoundingBox": None,
         "children": [
             {"id": "1:26", "name": "inner", "type": "TEXT",
              "absoluteBoundingBox": {"x": 10, "y": 30, "width": 50, "height": 20}},
         ]},
    ])
    report = _parse_node_layout_payload(payload, "1:23", unit="dp")
    ids = {e.id for e in report.elements}
    assert "ok" in ids
    assert "skipme" not in ids
    # We still walk children of a no-bbox node — inner has a real bbox.
    assert "inner" in ids


def test_render_screen_size_falls_back_to_frame_dims() -> None:
    payload = _figma_nodes_payload("1:23", frame_w=393, frame_h=852)
    report = _parse_node_layout_payload(payload, "1:23", unit="dp")
    assert report.screen_width == 393.0
    assert report.screen_height == 852.0


def test_render_screen_size_explicit_override() -> None:
    payload = _figma_nodes_payload("1:23", frame_w=1440, frame_h=900)
    report = _parse_node_layout_payload(
        payload, "1:23", screen_width=411, screen_height=891, unit="dp",
    )
    assert report.screen_width == 411.0
    assert report.screen_height == 891.0


def test_render_raises_on_missing_node_in_response() -> None:
    payload = {"nodes": {}}
    with pytest.raises(FigmaApiError) as exc:
        _parse_node_layout_payload(payload, "9:99", unit="dp")
    assert "9:99" in str(exc.value)


def test_render_raises_on_root_without_bbox() -> None:
    payload = {"nodes": {"1:23": {"document": {
        "id": "1:23", "name": "broken", "type": "FRAME",
        "absoluteBoundingBox": None,
        "children": [],
    }}}}
    with pytest.raises(FigmaApiError) as exc:
        _parse_node_layout_payload(payload, "1:23", unit="dp")
    assert "absoluteBoundingBox" in str(exc.value)


def test_render_container_propagates_to_children() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Bottom Nav", "type": "FRAME",
         "absoluteBoundingBox": {"x": 0, "y": 800, "width": 411, "height": 80},
         "children": [
             {"id": "1:25", "name": "nav_home", "type": "INSTANCE",
              "absoluteBoundingBox": {"x": 0, "y": 800, "width": 103, "height": 56}},
         ]},
    ])
    report = _parse_node_layout_payload(payload, "1:23", unit="dp")
    home = next(e for e in report.elements if e.id == "nav_home")
    assert home.container == "bottom_nav" and home.group is None


def test_fetch_node_layout_via_mock_http(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Title", "type": "TEXT",
         "absoluteBoundingBox": {"x": 24, "y": 80, "width": 363, "height": 32}},
    ])

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/files/abc/nodes"
        assert request.url.params["ids"] == "1:23"
        assert request.headers.get("X-Figma-Token") == "tok"
        return httpx.Response(200, json=payload)

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)
    monkeypatch.setenv("FIGMA_TOKEN", "tok")
    report = fetch_node_layout("abc", "1:23", unit="dp", http_client=client)
    assert report.screen_width == 411.0
    assert report.elements[0].id == "title"


# ============================================================================
# MCP wrapper for figma render
# ============================================================================


def test_mcp_figma_render_wrapper_matches_direct_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import importlib
    server_module = importlib.import_module("lumo.mcp.server")
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "btn_login", "type": "INSTANCE",
         "absoluteBoundingBox": {"x": 24, "y": 800, "width": 363, "height": 56}},
    ])
    monkeypatch.setattr(
        server_module,
        "figma_fetch_node_layout",
        lambda fk, nid, screen_width=None, screen_height=None, unit=None: _parse_node_layout_payload(
            payload, nid, screen_width=screen_width, screen_height=screen_height, unit=unit,
        ),
    )
    out = server_module.lumo_figma_render(file_key="abc", node_id="1:23", unit="dp")
    assert out["screen"]["width"] == 411
    assert out["elements"][0]["id"] == "btn_login"
    assert out["elements"][0]["role"] == "primary_action"
    assert out["elements"][0]["source"] == "measured"


def test_mcp_figma_render_normalises_node_id_dash_to_colon(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import importlib
    server_module = importlib.import_module("lumo.mcp.server")
    seen_ids: list[str] = []
    payload = _figma_nodes_payload("1:23", children=[])

    def fake(file_key: str, node_id: str, *, screen_width=None, screen_height=None, unit=None):
        seen_ids.append(node_id)
        return _parse_node_layout_payload(payload, node_id, unit="dp")

    monkeypatch.setattr(server_module, "figma_fetch_node_layout", fake)
    server_module.lumo_figma_render(file_key="abc", node_id="1-23", unit="dp")
    assert seen_ids == ["1:23"]


# ============================================================================
# 0.2.1 — role heuristic tightening
# ============================================================================


def test_small_button_is_still_a_button() -> None:
    """Size never decides the role: a 16dp layer named `button_3` is a
    button, and the tap-target check is what reports it as too small."""
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "button_3", "type": "FRAME",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 86, "height": 16}},
    ])
    e = _parse_node_layout_payload(payload, "1:23", unit="dp").elements[0]
    assert e.role == "primary_action"


def test_glyph_inside_a_button_is_part_of_it() -> None:
    """The 16dp decoration case the old 32dp gate guarded: a glyph named
    like a button inside a real button is a part of that button."""
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "btn_save", "type": "INSTANCE", "absoluteBoundingBox": _bbox(16, 800, 379, 48),
         "children": [{"id": "1:25", "name": "button_icon", "type": "INSTANCE",
                       "absoluteBoundingBox": _bbox(24, 816, 16, 16)}]},
    ])
    els = {e.id: e for e in _parse_node_layout_payload(payload, "1:23", unit="dp").elements}
    assert els["btn_save"].role == "primary_action"
    assert els["button_icon"].role == "decorative"


def test_input_needs_text_field_or_input_word() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Info field label", "type": "INSTANCE", "absoluteBoundingBox": _bbox(16, 100, 200, 20)},
        {"id": "1:25", "name": "ValueTextField", "type": "INSTANCE", "absoluteBoundingBox": _bbox(16, 200, 200, 48)},
        {"id": "1:26", "name": "Search Input", "type": "INSTANCE", "absoluteBoundingBox": _bbox(16, 300, 200, 48)},
    ])
    els = {e.id: e for e in _parse_node_layout_payload(payload, "1:23", unit="dp").elements}
    assert els["info_field_label"].role == "decorative"
    assert els["valuetextfield"].role == "input"
    assert els["search_input"].role == "input"


def test_role_button_borderline_44dp_still_primary_action() -> None:
    """The real bug the dogfood revealed: a 44dp value field is undersized
    on Android but Lumo MUST still classify it as primary_action so the
    finding fires. 32dp gate keeps borderline real buttons in the net.
    """
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "btn_submit", "type": "INSTANCE",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 343, "height": 44}},
    ])
    e = _parse_node_layout_payload(payload, "1:23", unit="dp").elements[0]
    assert e.role == "primary_action"


def test_role_loose_button_substring_no_longer_matches() -> None:
    """0.2.1: 'flutterbutton_2' used to match because of loose `"button" in
    name_lower` substring. Now requires INSTANCE type OR strict btn_*
    prefix. Loose substring on a plain FRAME → decorative/image fallback.
    """
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "flutterbutton_2", "type": "FRAME",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 380, "height": 32}},
    ])
    e = _parse_node_layout_payload(payload, "1:23", unit="dp").elements[0]
    assert e.role != "primary_action"


def test_role_instance_with_button_substring_still_matches() -> None:
    """INSTANCE type is the strong signal — even a name like 'PrimaryCTA'
    without 'btn' in it is treated as primary_action when it's a real
    component instance (and big enough).
    """
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "PrimaryCTA", "type": "INSTANCE",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 343, "height": 56}},
    ])
    e = _parse_node_layout_payload(payload, "1:23", unit="dp").elements[0]
    assert e.role == "primary_action"


def test_role_strict_btn_prefix_still_works() -> None:
    """Layers named with the strict `btn_*` convention remain primary_action
    even on plain FRAMEs (designer convention is sufficient signal when
    it's a deliberate prefix, not a loose substring).
    """
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "btn_continue", "type": "FRAME",
         "absoluteBoundingBox": {"x": 0, "y": 0, "width": 343, "height": 48}},
    ])
    e = _parse_node_layout_payload(payload, "1:23", unit="dp").elements[0]
    assert e.role == "primary_action"


# ============================================================================
# 0.2.2 — fill extraction (fg/bg on Element)
# ============================================================================


def _solid_fill(hex_rgb: str, alpha: float = 1.0) -> dict[str, Any]:
    """Helper: build a Figma SOLID fill dict from an #RRGGBB string."""
    r = int(hex_rgb[1:3], 16) / 255.0
    g = int(hex_rgb[3:5], 16) / 255.0
    b = int(hex_rgb[5:7], 16) / 255.0
    return {"type": "SOLID", "color": {"r": r, "g": g, "b": b, "a": alpha}}


def test_text_element_picks_up_fg_and_inherited_bg() -> None:
    """A TEXT child inside a filled container gets fg from own fill
    and bg from the ancestor's fill — the same way a reader sees it."""
    payload = {
        "nodes": {"1:1": {"document": {
            "id": "1:1", "name": "screen", "type": "FRAME",
            "absoluteBoundingBox": {"x": 0, "y": 0, "width": 400, "height": 800},
            "fills": [_solid_fill("#FFFFFF")],
            "children": [{
                "id": "1:2", "name": "Title", "type": "TEXT",
                "absoluteBoundingBox": {"x": 16, "y": 24, "width": 200, "height": 32},
                "fills": [_solid_fill("#1A1A1A")],
            }],
        }}}
    }
    report = _parse_node_layout_payload(payload, "1:1", unit="dp")
    t = report.elements[0]
    assert t.fg == "#1A1A1A"
    assert t.bg == "#FFFFFF"


def test_text_inherits_bg_from_nearest_filled_ancestor_not_root() -> None:
    """When a closer ancestor has a fill, it wins over the root."""
    payload = {
        "nodes": {"1:1": {"document": {
            "id": "1:1", "name": "screen", "type": "FRAME",
            "absoluteBoundingBox": {"x": 0, "y": 0, "width": 400, "height": 800},
            "fills": [_solid_fill("#FFFFFF")],  # white root
            "children": [{
                "id": "1:2", "name": "card", "type": "FRAME",
                "absoluteBoundingBox": {"x": 16, "y": 16, "width": 368, "height": 200},
                "fills": [_solid_fill("#F0F0F0")],  # grey card
                "children": [{
                    "id": "1:3", "name": "Label", "type": "TEXT",
                    "absoluteBoundingBox": {"x": 32, "y": 32, "width": 100, "height": 20},
                    "fills": [_solid_fill("#000000")],
                }],
            }],
        }}}
    }
    report = _parse_node_layout_payload(payload, "1:1", unit="dp")
    label = next(e for e in report.elements if e.id == "label")
    assert label.fg == "#000000"
    assert label.bg == "#F0F0F0"  # card, not the white root


def test_gradient_or_image_fill_returns_no_color() -> None:
    """Non-SOLID fills produce None — we don't lie about an averaged
    swatch for an unknown gradient or image."""
    payload = {
        "nodes": {"1:1": {"document": {
            "id": "1:1", "name": "screen", "type": "FRAME",
            "absoluteBoundingBox": {"x": 0, "y": 0, "width": 400, "height": 800},
            "fills": [{"type": "GRADIENT_LINEAR"}],
            "children": [{
                "id": "1:2", "name": "Text", "type": "TEXT",
                "absoluteBoundingBox": {"x": 0, "y": 0, "width": 200, "height": 20},
                "fills": [_solid_fill("#1A1A1A")],
            }],
        }}}
    }
    report = _parse_node_layout_payload(payload, "1:1", unit="dp")
    t = report.elements[0]
    assert t.fg == "#1A1A1A"
    assert t.bg is None  # root fill was a gradient, not exposed


def test_transparent_fill_below_threshold_is_skipped() -> None:
    """A fill with alpha 0.1 doesn't count — the element behaves as if
    it had no fill, and children inherit from further up."""
    payload = {
        "nodes": {"1:1": {"document": {
            "id": "1:1", "name": "screen", "type": "FRAME",
            "absoluteBoundingBox": {"x": 0, "y": 0, "width": 400, "height": 800},
            "fills": [_solid_fill("#FFFFFF")],
            "children": [{
                "id": "1:2", "name": "overlay", "type": "FRAME",
                "absoluteBoundingBox": {"x": 0, "y": 0, "width": 400, "height": 200},
                "fills": [_solid_fill("#000000", alpha=0.1)],  # nearly transparent
                "children": [{
                    "id": "1:3", "name": "T", "type": "TEXT",
                    "absoluteBoundingBox": {"x": 0, "y": 0, "width": 100, "height": 20},
                    "fills": [_solid_fill("#1A1A1A")],
                }],
            }],
        }}}
    }
    report = _parse_node_layout_payload(payload, "1:1", unit="dp")
    t = next(e for e in report.elements if e.id == "t")
    # bg comes from white root because the 0.1-alpha overlay was skipped
    assert t.bg == "#FFFFFF"


def test_non_text_element_records_bg_not_fg() -> None:
    """Container/shape roles don't get fg (no text to colour) but DO
    record bg for descendant inheritance and any future use."""
    payload = {
        "nodes": {"1:1": {"document": {
            "id": "1:1", "name": "screen", "type": "FRAME",
            "absoluteBoundingBox": {"x": 0, "y": 0, "width": 400, "height": 800},
            "fills": [_solid_fill("#FFFFFF")],
            "children": [{
                "id": "1:2", "name": "card", "type": "RECTANGLE",
                "absoluteBoundingBox": {"x": 16, "y": 16, "width": 368, "height": 200},
                "fills": [_solid_fill("#F0F0F0")],
            }],
        }}}
    }
    report = _parse_node_layout_payload(payload, "1:1", unit="dp")
    card = report.elements[0]
    assert card.fg is None
    assert card.bg == "#F0F0F0"


# ============================================================================
# 0.2.3 — dogfood fixes (design-system frame)
# ============================================================================


def _bbox(x: float, y: float, w: float, h: float) -> dict[str, float]:
    return {"x": x, "y": y, "width": w, "height": h}


def _by_id(payload: dict[str, Any], node_id: str = "1:23", **kw: Any) -> dict[str, Any]:
    report = _parse_node_layout_payload(payload, node_id, **{"unit": "dp", **kw})
    return {e.id: e for e in report.elements}


def test_instance_without_interactive_keyword_is_not_a_target() -> None:
    """In a design-system file titles and backgrounds are instances too."""
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Title", "type": "INSTANCE", "absoluteBoundingBox": _bbox(16, 60, 320, 40)},
        {"id": "1:25", "name": "Header", "type": "INSTANCE", "absoluteBoundingBox": _bbox(0, 400, 411, 36)},
    ])
    els = _by_id(payload)
    assert els["title"].role == "decorative"
    assert els["header"].role == "decorative"


def test_component_set_name_marks_variant_instance_as_button() -> None:
    """Variant components are named by properties; the set carries `Button`."""
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Primary", "type": "INSTANCE", "componentId": "c1",
         "absoluteBoundingBox": _bbox(16, 800, 379, 48)},
    ])
    payload["nodes"]["1:23"]["components"] = {"c1": {"name": "Type=Primary, Size=Medium", "componentSetId": "s1"}}
    payload["nodes"]["1:23"]["componentSets"] = {"s1": {"name": "Button"}}
    assert _by_id(payload)["primary"].role == "primary_action"


def test_layers_inside_a_target_are_not_separate_targets() -> None:
    """One 44pt button = one target, not three (container, bg, glyph)."""
    payload = _figma_nodes_payload("1:23", frame_w=402, children=[
        {"id": "1:24", "name": "Close Button", "type": "INSTANCE", "absoluteBoundingBox": _bbox(340, 60, 44, 44),
         "children": [
             {"id": "1:25", "name": "Surface", "type": "INSTANCE", "absoluteBoundingBox": _bbox(340, 60, 44, 44),
              "children": [
                  {"id": "1:26", "name": "Glyph", "type": "INSTANCE", "absoluteBoundingBox": _bbox(344, 64, 36, 36)},
              ]},
         ]},
    ])
    els = _by_id(payload)
    assert [e.id for e in els.values() if e.role == "primary_action"] == ["close_button"]


def test_list_item_instance_is_list_item() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Settings List Item", "type": "INSTANCE", "absoluteBoundingBox": _bbox(24, 200, 360, 44)},
    ])
    assert _by_id(payload)["settings_list_item"].role == "list_item"


def test_tab_word_is_nav_item_but_table_is_not() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Tab 2", "type": "INSTANCE", "absoluteBoundingBox": _bbox(150, 800, 100, 50)},
        {"id": "1:25", "name": "Table", "type": "FRAME", "absoluteBoundingBox": _bbox(0, 100, 411, 300)},
    ])
    els = _by_id(payload)
    assert els["tab_2"].role == "nav_item"
    assert els["table"].role == "decorative"


def test_icon_font_text_is_an_icon_not_text() -> None:
    """Material Symbols draws glyphs as TEXT ligatures; contrast rules for
    body text must not run on them."""
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "edit", "type": "TEXT", "style": {"fontFamily": "Material Symbols Rounded"},
         "absoluteBoundingBox": _bbox(16, 100, 24, 24)},
        {"id": "1:25", "name": "Label", "type": "TEXT", "style": {"fontFamily": "Inter"},
         "absoluteBoundingBox": _bbox(48, 100, 200, 24)},
    ])
    els = _by_id(payload)
    assert els["edit"].role == "icon"
    assert els["label"].role == "text"


def test_repeated_container_names_get_distinct_groups() -> None:
    """Two `content` frames in different places are two groups."""
    def row(i: int, y: float) -> dict[str, Any]:
        return {"id": f"1:{i}", "name": "content", "type": "FRAME",
                "absoluteBoundingBox": _bbox(16, y, 379, 56),
                "children": [{"id": f"1:{i}0", "name": f"t{i}", "type": "TEXT",
                              "absoluteBoundingBox": _bbox(32, y + 16, 100, 24)}]}

    payload = _figma_nodes_payload("1:23", children=[row(1, 100), row(2, 700)])
    els = _by_id(payload)
    assert els["t1"].container == "content" and els["t1"].group is None
    assert els["t2"].container == "content_2"


def test_unit_override_wins() -> None:
    payload = _figma_nodes_payload("1:23", frame_w=402)
    assert _parse_node_layout_payload(payload, "1:23", unit="dp").unit == "dp"


def test_text_nodes_carry_their_visible_characters() -> None:
    """Layer `price` reads "Total": content checks need the string, not the name."""
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "price", "type": "TEXT", "characters": "Total",
         "absoluteBoundingBox": _bbox(32, 336, 33, 16)},
        {"id": "1:25", "name": "Box", "type": "RECTANGLE", "absoluteBoundingBox": _bbox(0, 0, 10, 10)},
    ])
    els = _by_id(payload)
    assert els["price"].text == "Total"
    assert els["price"].to_dict()["text"] == "Total"
    assert els["box"].text is None
    assert "text" not in els["box"].to_dict()


def test_container_of_targets_is_not_a_target() -> None:
    """A tab bar holding tabs: the tabs are the targets, not the bar."""
    payload = _figma_nodes_payload("1:23", frame_w=390, children=[
        {"id": "1:24", "name": "Tab bar", "type": "FRAME", "absoluteBoundingBox": _bbox(0, 760, 390, 84),
         "children": [
             {"id": "1:25", "name": "Tab 1", "type": "INSTANCE", "absoluteBoundingBox": _bbox(0, 760, 130, 50)},
             {"id": "1:26", "name": "Tab 2", "type": "INSTANCE", "absoluteBoundingBox": _bbox(130, 760, 130, 50)},
         ]},
    ])
    els = _by_id(payload)
    assert els["tab_bar"].role == "decorative"
    assert els["tab_1"].role == "nav_item" and els["tab_2"].role == "nav_item"


def test_root_frame_name_does_not_demote_targets() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "btn_save", "type": "INSTANCE", "absoluteBoundingBox": _bbox(16, 800, 379, 48)},
    ])
    payload["nodes"]["1:23"]["document"]["name"] = "Settings list_item screen"
    assert _by_id(payload)["btn_save"].role == "primary_action"


def test_generated_group_names_never_collide_with_real_names() -> None:
    def frame(i: int, name: str, y: float) -> dict[str, Any]:
        return {"id": f"1:{i}", "name": name, "type": "FRAME", "absoluteBoundingBox": _bbox(16, y, 379, 56),
                "children": [{"id": f"1:{i}0", "name": f"t{i}", "type": "TEXT",
                              "absoluteBoundingBox": _bbox(32, y + 16, 100, 24)}]}
    payload = _figma_nodes_payload("1:23", children=[frame(1, "row", 100), frame(2, "row_2", 200), frame(3, "row", 300)])
    groups = [_by_id(payload)[f"t{i}"].container for i in (1, 2, 3)]
    assert len(set(groups)) == 3


def test_short_button_keywords_need_a_word_start() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Unlink notice", "type": "INSTANCE", "absoluteBoundingBox": _bbox(16, 100, 379, 48)},
        {"id": "1:25", "name": "Link Icon", "type": "INSTANCE", "absoluteBoundingBox": _bbox(16, 200, 120, 48)},
    ])
    els = _by_id(payload)
    assert els["unlink_notice"].role == "decorative"
    assert els["link_icon"].role == "primary_action"


def test_target_wrapping_one_inner_component_stays_one_target() -> None:
    """ListItem > ListItemContent (both look like list items): the outer row is the target."""
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Settings List Item", "type": "INSTANCE", "absoluteBoundingBox": _bbox(24, 200, 360, 44),
         "children": [
             {"id": "1:25", "name": "List Item Content", "type": "INSTANCE", "absoluteBoundingBox": _bbox(24, 202, 360, 40)},
         ]},
    ])
    els = _by_id(payload)
    assert els["settings_list_item"].role == "list_item"
    assert els["list_item_content"].role == "decorative"


def test_unit_is_required() -> None:
    """A frame width does not tell the platform: the caller must say it."""
    payload = _figma_nodes_payload("1:23", frame_w=402)
    with pytest.raises(TypeError):
        _parse_node_layout_payload(payload, "1:23")  # type: ignore[call-arg]
    assert _parse_node_layout_payload(payload, "1:23", unit="pt").unit == "pt"


def test_text_carries_font_size_and_weight() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Heading", "type": "TEXT", "characters": "Hi",
         "style": {"fontFamily": "Inter", "fontSize": 24, "fontWeight": 700},
         "absoluteBoundingBox": _bbox(16, 100, 200, 32)},
    ])
    e = _by_id(payload)["heading"]
    assert (e.font_size, e.font_weight) == (24.0, 700.0)
    assert e.to_dict()["font_size"] == 24.0


def test_tab_bar_and_nav_bar_names_are_not_items() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Nav Bar", "type": "INSTANCE", "absoluteBoundingBox": _bbox(0, 0, 411, 56)},
        {"id": "1:25", "name": "Tab bar", "type": "INSTANCE", "absoluteBoundingBox": _bbox(0, 800, 411, 84)},
        {"id": "1:26", "name": "nav_home", "type": "INSTANCE", "absoluteBoundingBox": _bbox(0, 800, 100, 56)},
    ])
    els = _by_id(payload)
    assert els["nav_bar"].role == "decorative" and els["tab_bar"].role == "decorative"
    assert els["nav_home"].role == "nav_item"


def test_word_anchors_work_at_the_end_of_a_layer_name() -> None:
    payload = _figma_nodes_payload("1:23", children=[
        {"id": "1:24", "name": "Tab", "type": "INSTANCE", "absoluteBoundingBox": _bbox(0, 800, 100, 50)},
    ])
    assert _by_id(payload)["tab"].role == "nav_item"


def test_tap_target_carries_its_frame_as_hit_area() -> None:
    from lumo.theory.core import check_layout, layout_from_dict

    payload = _figma_nodes_payload("1:23", frame_w=402, children=[
        {"id": "1:24", "name": "Close Button", "type": "INSTANCE", "absoluteBoundingBox": _bbox(340, 60, 32, 32)},
        {"id": "1:25", "name": "Title", "type": "TEXT", "absoluteBoundingBox": _bbox(16, 60, 200, 32)},
    ])
    report = _parse_node_layout_payload(payload, "1:23", unit="pt")
    els = {e.id: e for e in report.elements}
    assert (els["close_button"].hit_w, els["close_button"].hit_h) == (32.0, 32.0)
    assert els["title"].hit_w is None
    findings = check_layout(layout_from_dict(report.to_dict())).findings
    small = [f for f in findings if f.check == "fitts_undersized_target"]
    assert [(f.elements, f.severity) for f in small] == [(("close_button",), "high")]
