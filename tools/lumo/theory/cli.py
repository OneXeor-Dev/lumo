"""CLI for theory_check.

Usage:
    lumo-theory check --layout path/to/layout.json [--json]
    cat layout.json | lumo-theory check --layout - [--json]

Layout JSON schema (see SKILL.md for full spec):
{
  "screen":  { "width": 411, "height": 891, "unit": "dp" },
  "source":  "measured" | "code-estimated" | "description-estimated",
  "elements": [
    {
      "id": "btn_continue",
      "role": "primary_action",
      "x": 24, "y": 800, "w": 363, "h": 56,
      "group": "form_actions",
      "weight": "primary"
    },
    ...
  ]
}
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from lumo.theory.core import Layout, check_layout, layout_from_dict


def _load_layout(source: str, unit: Literal["dp", "pt"] | None = None) -> Layout:
    raw = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    return layout_from_dict(json.loads(raw), unit=unit)


def _print_human(report: Any) -> None:
    if not report.findings:
        print("OK  no theory_check findings.")
        print(f"    source: {report.source}")
        return

    counts = report.counts_by_severity
    severity_summary = ", ".join(
        f"{n} {sev}" for sev, n in sorted(counts.items(), key=lambda x: x[0])
    )
    print(f"FOUND  {len(report.findings)} findings ({severity_summary})")
    print(f"       source: {report.source}\n")

    for i, f in enumerate(report.findings, 1):
        elements = ", ".join(f.elements)
        print(f"  {i}. [{f.severity.upper():8}] {f.check}")
        print(f"     elements: {elements}")
        print(f"     {f.message}")
        print(f"     → {f.recommendation}")
        if f.metric:
            metric_str = ", ".join(f"{k}={v:.2f}" for k, v in f.metric.items())
            print(f"     metric: {metric_str}")
        print()


def _print_json(report: Any) -> None:
    payload = {
        "source": report.source,
        "counts_by_severity": report.counts_by_severity,
        "findings": [asdict(f) for f in report.findings],
    }
    print(json.dumps(payload, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lumo-theory",
        description="Cognitive-science layout checks for mobile UI.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    check = sub.add_parser("check", help="Check a layout against Fitts / Hick / Gestalt / Reach.")
    group = check.add_mutually_exclusive_group(required=True)
    group.add_argument("--layout", help="Path to layout JSON, or '-' for stdin.")
    group.add_argument(
        "--from",
        dest="from_dir",
        help=(
            "Directory of layout JSON files (e.g. `build/lumo/` output of "
            "`lumo-render compose --out`). Every *.json is checked in turn; "
            "`ast-unresolved` elements are skipped per the honesty rule."
        ),
    )
    check.add_argument("--json", action="store_true", help="Emit JSON.")
    check.add_argument(
        "--platform",
        choices=["android", "ios"],
        default=None,
        help=(
            "Override the screen unit before checks. `android` forces dp + "
            "48dp Material tap target; `ios` forces pt + 44pt Apple HIG. "
            "Without this flag the layout JSON must set `screen.unit`."
        ),
    )

    args = parser.parse_args(argv)

    if args.cmd == "check":
        if args.from_dir:
            return _run_from_dir(args.from_dir, json_output=args.json, platform=args.platform)
        try:
            layout = _load_layout(args.layout, _platform_unit(args.platform))
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        report = check_layout(layout)
        if args.json:
            _print_json(report)
        else:
            _print_human(report)
        return 0 if not report.findings else 1

    return 2


def _platform_unit(platform: str | None) -> Literal["dp", "pt"] | None:
    """--platform as a unit. dp and pt are both density-independent, so
    coordinates are not scaled; only the tap-target minimum changes."""
    if platform is None:
        return None
    return "dp" if platform == "android" else "pt"


def _run_from_dir(dir_path: str, *, json_output: bool, platform: str | None = None) -> int:
    """Run theory_check against every layout JSON in a directory.

    Returns 0 if no file had findings, 1 if any file did, 2 if the
    directory was empty / unreadable.
    """
    root = Path(dir_path)
    if not root.is_dir():
        raise SystemExit(f"--from path is not a directory: {dir_path}")
    files = sorted(root.glob("*.json"))
    if not files:
        print(f"WARN  no *.json files in {dir_path}", file=sys.stderr)
        return 2

    any_findings = False
    aggregated: list[dict[str, Any]] = []
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            layout = layout_from_dict(data, unit=_platform_unit(platform))
        except (KeyError, ValueError) as exc:
            print(f"SKIP  {f.name}: {exc}", file=sys.stderr)
            continue
        report = check_layout(layout)
        if json_output:
            aggregated.append({
                "file": f.name,
                "source": report.source,
                "counts_by_severity": report.counts_by_severity,
                "findings": [asdict(x) for x in report.findings],
            })
        else:
            print(f"=== {f.name} ===")
            _print_human(report)
            print()
        if report.findings:
            any_findings = True

    if json_output:
        print(json.dumps(aggregated, indent=2))
    return 1 if any_findings else 0


if __name__ == "__main__":
    sys.exit(main())
