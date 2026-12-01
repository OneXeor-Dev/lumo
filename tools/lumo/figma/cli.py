"""CLI for `lumo-figma` — compare Figma design tokens against code.

Usage:
    # Diff a Figma file against a `lumo-audit` JSON report on disk.
    lumo-figma diff --file-key abc123 --audit audit.json

    # Or against a live repo (runs `lumo-audit` inline).
    lumo-figma diff --file-key abc123 --root path/to/repo

    # Pick a specific variable-collection mode (default: each collection's
    # default mode).
    lumo-figma diff --file-key abc123 --root . --mode Dark

    # Lower the missing-token threshold for noisier projects.
    lumo-figma diff --file-key abc123 --audit a.json --missing-threshold 5

    # Machine-readable.
    lumo-figma diff --file-key abc123 --audit a.json --json

Auth:
    Set FIGMA_TOKEN in the environment. We never read the token from a
    CLI flag — flags end up in shell history. Generate a personal access
    token at https://www.figma.com/developers and export it before
    running:

        export FIGMA_TOKEN=figd_xxx…
        lumo-figma diff --file-key … --audit …

Exit codes:
    0 — Figma and code are in lock-step (no missing-from-figma values).
    1 — Drift detected (at least one missing-from-figma).
    2 — Argument / config / API error.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from lumo.audit.core import scan_repo
from lumo.figma.core import (
    FigmaApiError,
    FigmaDiffReport,
    FigmaTokens,
    diff_against_audit,
    fetch_node_layout,
    fetch_tokens,
    parse_figma_url,
)


# ============================================================================
# Audit input — file or live scan
# ============================================================================


def _load_audit_payload(args: argparse.Namespace) -> dict[str, Any]:
    """Return a `lumo-audit` JSON payload — either from disk or live."""
    if args.audit and args.root:
        raise SystemExit("Pass --audit OR --root, not both.")
    if not args.audit and not args.root:
        raise SystemExit("Pass --audit <path.json> or --root <repo path>.")

    if args.audit:
        path = Path(args.audit)
        try:
            return _to_dict(json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            raise SystemExit(f"audit file not found: {path}")
        except json.JSONDecodeError as e:
            raise SystemExit(f"audit file is not valid JSON: {path}: {e}")

    # Live scan via the in-process scan_repo. We import locally to keep
    # the CLI module's `import time` cheap when the user passed --audit.
    report = scan_repo(args.root)
    return {
        "files_scanned": report.files_scanned,
        "scale_observations": [
            {
                "kind": obs.kind,
                "total_literals": obs.total_literals,
                "values_by_frequency": [
                    {"value": v, "count": c} for v, c in obs.values_by_frequency
                ],
            }
            for obs in report.scale_observations
        ],
        "findings": [asdict(f) for f in report.findings],
    }


def _to_dict(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SystemExit("audit JSON must be an object")
    return value


# ============================================================================
# Rendering
# ============================================================================


def _render_human(figma: FigmaTokens, report: FigmaDiffReport) -> str:
    lines: list[str] = []
    lines.append(f"# Lumo ↔ Figma — file {report.file_key} (mode: {report.mode_label})\n")

    figma_total = (
        len(figma.colors) + len(figma.floats) + len(figma.strings) + len(figma.booleans)
    )
    lines.append(f"- Figma tokens fetched: **{figma_total}** "
                 f"({len(figma.colors)} COLOR, {len(figma.floats)} FLOAT, "
                 f"{len(figma.strings)} STRING, {len(figma.booleans)} BOOLEAN)")
    lines.append(f"- Matched in code: **{report.summary_counts.get('matched', 0)}**")
    lines.append(f"- Unused in code: **{report.summary_counts.get('unused_in_code', 0)}**")
    lines.append(
        f"- Used in code but missing from Figma: "
        f"**{report.summary_counts.get('missing_from_figma', 0)}**\n"
    )

    if report.matched:
        lines.append("## Matched tokens\n")
        lines.append("| Token | Type | Value | Code kind | Code uses |")
        lines.append("|---|---|---|---|---|")
        for match in report.matched:
            lines.append(
                f"| `{match.token.name}` | {match.token.type} | "
                f"`{match.token.value_canonical}` | {match.code_kind} | "
                f"{match.code_occurrences} |"
            )
        lines.append("")

    if report.unused_in_code:
        lines.append("## Unused in code\n")
        lines.append(
            "Tokens declared in Figma whose value is never literal-used in code. "
            "Note: matches are by VALUE — a token may still be used via theme "
            "indirection (`MaterialTheme.colorScheme.*`, `LocalDimensions.*`) "
            "without showing up here. Treat this list as candidates for review, "
            "not as a hit-list for deletion.\n"
        )
        lines.append("| Token | Type | Value | Collection |")
        lines.append("|---|---|---|---|")
        for unused in report.unused_in_code:
            lines.append(
                f"| `{unused.token.name}` | {unused.token.type} | "
                f"`{unused.token.value_canonical}` | {unused.token.collection} |"
            )
        lines.append("")

    if report.missing_from_figma:
        lines.append("## Missing from Figma\n")
        lines.append(
            "Hardcoded values used heavily in code with no matching Figma token. "
            "Strong candidates for promotion to the design system.\n"
        )
        lines.append("| Value | Kind | Uses |")
        lines.append("|---|---|---|")
        for missing in report.missing_from_figma:
            lines.append(
                f"| `{missing.value}` | {missing.code_kind} | "
                f"{missing.code_occurrences} |"
            )
        lines.append("")

    if not (report.matched or report.unused_in_code or report.missing_from_figma):
        lines.append("✓ Figma file has no COLOR / FLOAT variables, or no "
                     "comparable values in the audit payload.\n")

    return "\n".join(lines)


def _render_json(figma: FigmaTokens, report: FigmaDiffReport) -> str:
    payload = {
        "file_key": report.file_key,
        "mode_label": report.mode_label,
        "summary_counts": dict(report.summary_counts),
        "matched": [
            {
                "token": _token_to_dict(m.token),
                "code_kind": m.code_kind,
                "code_occurrences": m.code_occurrences,
            }
            for m in report.matched
        ],
        "unused_in_code": [
            {"token": _token_to_dict(u.token)} for u in report.unused_in_code
        ],
        "missing_from_figma": [
            {
                "value": m.value,
                "code_kind": m.code_kind,
                "code_occurrences": m.code_occurrences,
            }
            for m in report.missing_from_figma
        ],
        "figma_token_counts": {
            "COLOR": len(figma.colors),
            "FLOAT": len(figma.floats),
            "STRING": len(figma.strings),
            "BOOLEAN": len(figma.booleans),
        },
    }
    return json.dumps(payload, indent=2)


def _token_to_dict(token: Any) -> dict[str, Any]:
    return {
        "id": token.id,
        "name": token.name,
        "type": token.type,
        "collection": token.collection,
        "mode_name": token.mode_name,
        "value": token.value_canonical,
        "is_alias_resolved": token.is_alias_resolved,
    }


# ============================================================================
# Entry point
# ============================================================================


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lumo-figma",
        description="Compare Figma design tokens against the code's measured scale.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    diff = sub.add_parser("diff", help="Diff Figma tokens against a code audit.")
    diff.add_argument(
        "--file-key",
        default=None,
        help="Figma file key (the `abc123` part of a Figma URL).",
    )
    diff.add_argument(
        "--url",
        default=None,
        help="Or pass a Figma URL — we'll extract the file key for you.",
    )
    diff.add_argument(
        "--audit",
        default=None,
        help="Path to a lumo-audit --json output to compare against.",
    )
    diff.add_argument(
        "--root",
        default=None,
        help="Or scan this repo root with lumo-audit inline.",
    )
    diff.add_argument(
        "--mode",
        default=None,
        help="Variable-collection mode name (default: each collection's default).",
    )
    diff.add_argument(
        "--missing-threshold",
        type=int,
        default=3,
        help="Min code occurrences before a value is flagged 'missing from Figma'.",
    )
    diff.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    diff.add_argument(
        "--out",
        default=None,
        help="Also write a markdown report to this path.",
    )

    render = sub.add_parser(
        "render",
        help="Render a Figma frame to a Lumo layout JSON (source: measured).",
    )
    render.add_argument(
        "--file-key",
        default=None,
        help="Figma file key (the `abc123` part of a Figma URL).",
    )
    render.add_argument(
        "--node-id",
        default=None,
        help="Figma node id (e.g. `1:23`). Get it from the URL's `node-id=`.",
    )
    render.add_argument(
        "--url",
        default=None,
        help="Or pass a Figma URL — file key + node id extracted automatically.",
    )
    render.add_argument(
        "--screen-width",
        type=float,
        default=None,
        help=(
            "Override the root frame width. Default: use Figma's own frame width. "
            "Useful when the Figma artboard is at 1440px but you want lumo-theory "
            "to apply at 411dp."
        ),
    )
    render.add_argument(
        "--screen-height",
        type=float,
        default=None,
        help="Override the root frame height.",
    )
    render.add_argument(
        "--unit",
        choices=["dp", "pt"],
        default=None,
        help=(
            "Layout unit (default dp). Pass pt for an iOS design: it decides the "
            "tap-target minimum (44pt / 48dp). A frame width does not tell the platform."
        ),
    )
    render.add_argument(
        "--json",
        action="store_true",
        help="Emit Lumo-schema layout JSON to stdout (default: human-readable text).",
    )
    render.add_argument(
        "--out",
        default=None,
        help="Also write the layout JSON to this file (always JSON, regardless of --json).",
    )

    annotate = sub.add_parser(
        "annotate",
        help="Overlay lumo-theory findings on a Figma frame PNG (requires Pillow).",
    )
    annotate.add_argument(
        "--file-key", default=None,
        help="Figma file key. Together with --node-id, lets us auto-export the PNG.",
    )
    annotate.add_argument(
        "--node-id", default=None,
        help="Figma node id (e.g. 1:23). With --file-key triggers an auto PNG fetch.",
    )
    annotate.add_argument(
        "--url", default=None,
        help="Or pass a Figma URL — file key + node id parsed automatically.",
    )
    annotate.add_argument(
        "--png-in", default=None,
        help=(
            "Local PNG to annotate. If omitted, we fetch via /v1/images using "
            "--file-key + --node-id (or --url)."
        ),
    )
    annotate.add_argument(
        "--layout", required=True,
        help="Path to a lumo-figma render --json output (the layout JSON).",
    )
    annotate.add_argument(
        "--findings", required=True,
        help="Path to a lumo-theory --json output (the findings JSON).",
    )
    annotate.add_argument(
        "--out", required=True,
        help="Destination PNG path.",
    )
    annotate.add_argument(
        "--scale", type=float, default=2.0,
        help="Multiplier from layout coords to PNG pixels (default 2 — Figma exports at scale=2).",
    )
    annotate.add_argument(
        "--severity",
        action="append",
        default=None,
        help=(
            "Which severities to draw. Pass multiple times. Default: only "
            "HIGH + CRITICAL. Example: --severity high --severity medium."
        ),
    )

    args = parser.parse_args(argv)

    if args.cmd == "diff":
        file_key = args.file_key
        if not file_key and args.url:
            parsed = parse_figma_url(args.url)
            file_key = parsed.file_key
        if not file_key:
            print(
                "Pass --file-key <key> or --url <figma-url>.",
                file=sys.stderr,
            )
            return 2

        audit_payload = _load_audit_payload(args)

        try:
            figma = fetch_tokens(file_key, mode=args.mode)
        except FigmaApiError as e:
            print(f"figma: {e}", file=sys.stderr)
            return 2

        report = diff_against_audit(
            figma,
            audit_payload,
            missing_threshold=args.missing_threshold,
        )

        if args.json:
            print(_render_json(figma, report))
        else:
            print(_render_human(figma, report))

        if args.out:
            Path(args.out).write_text(_render_human(figma, report), encoding="utf-8")

        return 1 if report.summary_counts.get("missing_from_figma", 0) > 0 else 0

    if args.cmd == "render":
        file_key = args.file_key
        node_id = args.node_id
        if args.url:
            parsed = parse_figma_url(args.url)
            file_key = file_key or parsed.file_key
            node_id = node_id or parsed.node_id
        if not file_key or not node_id:
            print(
                "Pass --file-key <key> --node-id <id>, or --url <figma-url>.",
                file=sys.stderr,
            )
            return 2

        try:
            render_report = fetch_node_layout(
                file_key,
                node_id,
                screen_width=args.screen_width,
                screen_height=args.screen_height,
                unit=args.unit,
            )
        except FigmaApiError as e:
            print(f"figma: {e}", file=sys.stderr)
            return 2

        payload = render_report.to_dict()
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            _print_render_text(render_report)
        if args.out:
            Path(args.out).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return 0 if render_report.elements else 2

    if args.cmd == "annotate":
        return _run_annotate(args)

    return 2


def _run_annotate(args: argparse.Namespace) -> int:
    """Handler for `lumo-figma annotate`. Auto-fetches the PNG from Figma
    when --png-in is absent and --file-key/--node-id (or --url) are
    provided.
    """
    from lumo.figma.annotate import annotate_png
    from lumo.figma.core import download_node_image

    file_key = args.file_key
    node_id = args.node_id
    if args.url:
        parsed = parse_figma_url(args.url)
        file_key = file_key or parsed.file_key
        node_id = node_id or parsed.node_id

    # Source PNG — local or auto-fetch.
    png_in = args.png_in
    if png_in is None:
        if not file_key or not node_id:
            print(
                "Either pass --png-in <path>, or --file-key + --node-id (or --url) "
                "to auto-fetch the PNG via /v1/images.",
                file=sys.stderr,
            )
            return 2
        try:
            tmp = Path(args.out).with_suffix(".source.png")
            download_node_image(file_key, node_id, tmp, scale=args.scale)
            png_in = str(tmp)
        except FigmaApiError as e:
            print(f"figma: {e}", file=sys.stderr)
            return 2

    # Load layout + findings JSON.
    try:
        layout = json.loads(Path(args.layout).read_text(encoding="utf-8"))
        findings_payload = json.loads(Path(args.findings).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"failed to read layout/findings JSON: {e}", file=sys.stderr)
        return 2

    findings = findings_payload.get("findings", [])
    severities = args.severity or ["critical", "high"]
    try:
        out_path = annotate_png(
            png_in=png_in,
            layout=layout,
            findings=findings,
            png_out=args.out,
            scale=args.scale,
            severities=severities,
        )
    except ImportError as e:
        print(str(e), file=sys.stderr)
        return 2
    print(f"OK  annotated PNG → {out_path}")
    return 0


def _print_render_text(report: Any) -> None:
    """Human-readable summary for `lumo-figma render`."""
    print(
        f"screen {report.screen_width:g}x{report.screen_height:g}{report.unit}  "
        f"elements={len(report.elements)}  source=measured"
    )
    for e in report.elements:
        if e.x is None:
            print(f"  {e.id:<28} {e.role:<16} UNRESOLVED — {e.reason}")
        else:
            print(
                f"  {e.id:<28} {e.role:<16} "
                f"x={e.x:.1f} y={e.y:.1f} w={e.w:.1f} h={e.h:.1f}"
            )


if __name__ == "__main__":
    sys.exit(main())
