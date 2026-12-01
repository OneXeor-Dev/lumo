"""Cognitive-science layout checks for mobile UI.

Input is a structured layout description. The checks here are deliberately
conservative: every finding has a clear actionable recommendation, and every
metric is either device-independent or comes with explicit caveats.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal

from lumo.wcag.core import check_pair

Confidence = Literal["measured", "ast-resolved", "code-estimated", "description-estimated"]
Severity = Literal["critical", "high", "medium", "low", "info"]
Role = Literal[
    "primary_action",
    "secondary_action",
    "nav_item",
    "tab",
    "list_item",
    "input",
    "icon_button",
    "text",
    "image",
    "decorative",
]

# Min tap target per platform (Apple HIG 44pt, Material 48dp). Use the
# stricter of the two when the platform is unknown.
MIN_TAP_TARGET_DP = 48.0
MIN_TAP_TARGET_PT = 44.0

# Hick "comfort ceiling" for equally-weighted choices in a single navigation
# scope. Beyond this, decision time grows enough that visual hierarchy or
# grouping is required. 5 is Material's bottom-nav cap; we flag from 6.
HICK_EQUAL_WEIGHT_CEILING = 5
# Roles the user taps. One list for every producer (renderers) and check.
INTERACTIVE_ROLES = frozenset({
    "primary_action", "secondary_action", "nav_item", "tab", "list_item", "input", "icon_button",
})
# Roles that compete as one decision (buttons, tabs, nav items). List rows
# and inputs are scanned top to bottom, not chosen among — a 6-row
# settings list is not a Hick overload.
HICK_CHOICE_ROLES = frozenset({
    "primary_action", "secondary_action", "nav_item", "tab", "icon_button",
})

# Top corners on a phone are the hardest area to reach with one hand
# regardless of grip size. We flag primary actions that fall there.
TOP_CORNER_HEIGHT_FRACTION = 0.25  # top quarter of the screen
SIDE_CORNER_WIDTH_FRACTION = 0.25  # leftmost/rightmost quarter
PRIMARY_PREFERRED_BOTTOM_FRACTION = 0.5  # primary actions belong below midline


# ============================================================================
# Input data model
# ============================================================================


@dataclass(frozen=True)
class Screen:
    width: float
    height: float
    unit: Literal["dp", "pt"] = "dp"

    @property
    def min_tap_target(self) -> float:
        return MIN_TAP_TARGET_DP if self.unit == "dp" else MIN_TAP_TARGET_PT


@dataclass(frozen=True)
class Element:
    id: str
    role: Role
    x: float
    y: float
    w: float
    h: float
    group: str | None = None  # logical group for Gestalt proximity check
    weight: Literal["primary", "secondary", "equal"] = "equal"
    # 0.2.2: foreground/background as `#RRGGBB`. Populated by
    # lumo-figma render (Figma fills). Triggers the WCAG contrast check
    # when both are present and role is `text`.
    fg: str | None = None
    bg: str | None = None
    # Touch container size, when the visible element is smaller than the
    # actual hit target. Material `IconButton` is the canonical case:
    # 24dp visible glyph inside a 48dp invisible touch container. When
    # set, the Fitts undersized-target check uses these instead of w/h.
    hit_w: float | None = None
    hit_h: float | None = None
    # Structural container (e.g. Figma layer frame). Hick uses it as the
    # choice scope when `group` is absent; Gestalt never reads it.
    container: str | None = None
    # Text size / weight in dp/pt. Decide WCAG large text for contrast.
    font_size: float | None = None
    font_weight: float | None = None

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    @property
    def smaller_side(self) -> float:
        return min(self.w, self.h)

    @property
    def touch_smaller_side(self) -> float:
        """Smaller side of the touch container — uses hit_w/hit_h when
        explicitly declared, else falls back to the visible bbox.

        Rationale: Material `IconButton` and SwiftUI `Button` give you a
        ≥48dp / 44pt touch target by default even when the visible glyph
        is 24dp. Without this distinction the Fitts check fires on every
        compliant icon button.
        """
        w = self.hit_w if self.hit_w is not None else self.w
        h = self.hit_h if self.hit_h is not None else self.h
        return min(w, h)

    @property
    def has_declared_hit_area(self) -> bool:
        return self.hit_w is not None or self.hit_h is not None

    def is_interactive(self) -> bool:
        return self.role in INTERACTIVE_ROLES


@dataclass(frozen=True)
class Layout:
    screen: Screen
    elements: tuple[Element, ...]
    source: Confidence = "description-estimated"
    # Elements the layout declares but could not measure (no coordinates).
    unresolved_ids: frozenset[str] = frozenset()


def layout_from_dict(data: dict[str, Any], *, unit: Literal["dp", "pt"] | None = None) -> Layout:
    """Parse a Lumo layout JSON into a Layout. The one parser shared by the
    theory and parity CLIs and the MCP server.

    Elements with `source == "ast-unresolved"` or a missing coordinate have
    no geometry to check; their ids go to `Layout.unresolved_ids`, so a
    check that only needs presence (parity) still sees them.

    The platform decides the tap-target minimum (44pt iOS / 48dp Android),
    so it is never guessed: `unit` (an explicit override) or
    `screen.unit` must say it.
    """
    screen_unit = unit or data["screen"].get("unit")
    if screen_unit not in ("dp", "pt"):
        raise ValueError(
            "screen.unit is required: 'pt' for iOS or 'dp' for Android "
            f"(got {screen_unit!r})"
        )
    screen = Screen(
        width=float(data["screen"]["width"]),
        height=float(data["screen"]["height"]),
        unit=screen_unit,
    )
    elements_list: list[Element] = []
    unresolved: set[str] = set()
    for e in data.get("elements", []):
        if e.get("source") == "ast-unresolved" or any(e.get(k) is None for k in ("x", "y", "w", "h")):
            unresolved.add(str(e["id"]))
            continue
        elements_list.append(
            Element(
                id=str(e["id"]),
                role=e["role"],
                x=float(e["x"]),
                y=float(e["y"]),
                w=float(e["w"]),
                h=float(e["h"]),
                group=e.get("group"),
                weight=e.get("weight", "equal"),
                fg=e.get("fg"),
                bg=e.get("bg"),
                hit_w=float(e["hit_w"]) if e.get("hit_w") is not None else None,
                hit_h=float(e["hit_h"]) if e.get("hit_h") is not None else None,
                container=e.get("container"),
                font_size=float(e["font_size"]) if e.get("font_size") is not None else None,
                font_weight=float(e["font_weight"]) if e.get("font_weight") is not None else None,
            )
        )
    return Layout(
        screen=screen,
        elements=tuple(elements_list),
        source=data.get("source", "description-estimated"),
        unresolved_ids=frozenset(unresolved),
    )


# ============================================================================
# Output data model
# ============================================================================


@dataclass(frozen=True)
class Finding:
    check: str
    severity: Severity
    confidence: Confidence
    elements: tuple[str, ...]
    message: str
    recommendation: str
    metric: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class ReportSummary:
    findings: tuple[Finding, ...]
    source: Confidence

    @property
    def counts_by_severity(self) -> dict[Severity, int]:
        counts: dict[Severity, int] = {}
        for f in self.findings:
            counts[f.severity] = counts.get(f.severity, 0) + 1
        return counts


# ============================================================================
# Helpers
# ============================================================================


def _fitts_index_of_difficulty(distance: float, target_smaller_side: float) -> float:
    """Shannon's Fitts ID = log2(D/W + 1). Dimensionless, device-independent.

    A higher ID means a harder-to-acquire target relative to others on the
    same screen. We never multiply by an unknown `b` constant — that's the
    part that produces shaky absolute times.
    """
    if target_smaller_side <= 0:
        return float("inf")
    return math.log2(distance / target_smaller_side + 1)


# ============================================================================
# Check 1a — Tap-target minimum (touch container, not visible glyph)
# ============================================================================


def _tap_target_finding(el: Element, layout: Layout, touch_side: float, min_target: float) -> Finding:
    """Build a `fitts_undersized_target` finding for one element.

    Two paths:
    - hit_w/hit_h declared and still under minimum → HIGH (real defect).
    - Only visible bbox available → MEDIUM "verify in code" (we cannot
      tell from a Figma frame whether Compose's default 48dp IconButton
      wrapping is in place).
    """
    unit = layout.screen.unit
    if el.has_declared_hit_area:
        return Finding(
            check="fitts_undersized_target",
            severity="high",
            confidence=layout.source,
            elements=(el.id,),
            message=(
                f"Element '{el.id}' has a touch container of "
                f"{touch_side:.0f}{unit} on its shorter side, below the "
                f"minimum tap target ({min_target:.0f}{unit})."
            ),
            recommendation=(
                f"Increase the hit area to at least {min_target:.0f}{unit} "
                "(Compose: Modifier.minimumInteractiveComponentSize; "
                "SwiftUI: .contentShape with padding; "
                "UIKit: hitTest override)."
            ),
            metric={"smaller_side": touch_side, "minimum": min_target},
        )
    return Finding(
        check="fitts_undersized_target",
        severity="medium",
        confidence=layout.source,
        elements=(el.id,),
        message=(
            f"Element '{el.id}' is {touch_side:.0f}{unit} on its shorter "
            f"side (visible bounds). Verify the touch container is "
            f"≥{min_target:.0f}{unit} — Compose IconButton and SwiftUI "
            f"Button both wrap their content in a {min_target:.0f}{unit} "
            f"hit area by default, so the visible glyph being smaller is "
            f"normal."
        ),
        recommendation=(
            "If the element is a bare Icon / Image / Text used as a tap "
            "target (no IconButton / Button wrapper), extend the hit area "
            "(Compose: Modifier.minimumInteractiveComponentSize; "
            "SwiftUI: .contentShape with padding; UIKit: hitTest override). "
            "Add `hit_w`/`hit_h` to this element in the layout JSON when "
            "known to upgrade this finding to a definite fail or clear it."
        ),
        metric={"smaller_side": touch_side, "minimum": min_target},
    )


def _check_tap_target(layout: Layout) -> list[Finding]:
    """Emit `fitts_undersized_target` for every interactive element whose
    touch container is below the platform minimum (48dp Android, 44pt iOS).

    Independent of Fitts relative-difficulty: an undersized target is a
    defect regardless of how it compares to other targets on screen.
    """
    min_target = layout.screen.min_tap_target
    findings: list[Finding] = []
    for el in layout.elements:
        if not el.is_interactive():
            continue
        touch_side = el.touch_smaller_side
        if touch_side >= min_target:
            continue
        findings.append(_tap_target_finding(el, layout, touch_side, min_target))
    return findings


# ============================================================================
# Check 1b — Fitts relative difficulty
# ============================================================================


# Relative-difficulty threshold: a target that costs ≥40% more movement-cost
# bits than the median target on this screen.
FITTS_DIFFICULTY_RATIO = 1.4


def _check_fitts(layout: Layout) -> list[Finding]:
    """Flag primary actions whose Fitts index of difficulty is much higher
    than the median interactive target on the screen.

    Uses screen centre as the reference origin (most defensible default
    for "first tap on entering screen"). The undersized-target check is
    its own function — see `_check_tap_target`.
    """
    interactive = [e for e in layout.elements if e.is_interactive()]
    if len(interactive) < 2:
        return []

    origin_x = layout.screen.width / 2
    origin_y = layout.screen.height / 2

    ids: list[tuple[Element, float]] = []
    for el in interactive:
        d = math.hypot(el.cx - origin_x, el.cy - origin_y)
        idx = _fitts_index_of_difficulty(d, el.smaller_side)
        ids.append((el, idx))

    median_id = sorted(idx for _, idx in ids)[len(ids) // 2]
    if median_id <= 0:
        return []

    findings: list[Finding] = []
    for el, idx in ids:
        if el.weight != "primary":
            continue
        if idx / median_id < FITTS_DIFFICULTY_RATIO:
            continue
        findings.append(Finding(
            check="fitts_difficult_primary",
            severity="medium",
            confidence=layout.source,
            elements=(el.id,),
            message=(
                f"Primary action '{el.id}' has Fitts index of difficulty "
                f"{idx:.2f}, while the median interactive target on this "
                f"screen is {median_id:.2f} ({idx / median_id:.2f}× harder)."
            ),
            recommendation=(
                "Primary actions should be among the easiest-to-acquire "
                "targets on the screen. Move it closer to the thumb-rest "
                "area (bottom-centre on phones) or enlarge it."
            ),
            metric={"id_target": idx, "id_median": median_id},
        ))
    return findings


# ============================================================================
# Check 2 — Hick overload
# ============================================================================


def _check_hick(layout: Layout) -> list[Finding]:
    """Flag groups where many equally-weighted choices coexist without
    visual hierarchy. We only have signal here when elements share a `group`
    and all are marked weight='equal'.
    """
    groups: dict[str, list[Element]] = {}
    for el in layout.elements:
        scope = el.group or el.container
        if scope and el.role in HICK_CHOICE_ROLES and el.weight == "equal":
            groups.setdefault(scope, []).append(el)

    findings: list[Finding] = []
    for group_id, members in groups.items():
        n = len(members)
        if n > HICK_EQUAL_WEIGHT_CEILING:
            findings.append(
                Finding(
                    check="hick_overload",
                    severity="medium",
                    confidence=layout.source,
                    elements=tuple(m.id for m in members),
                    message=(
                        f"Group '{group_id}' has {n} equally-weighted choices. "
                        f"Hick's law: decision time grows logarithmically with "
                        f"choice count, and beyond {HICK_EQUAL_WEIGHT_CEILING} "
                        f"options users start to slow down or skim past."
                    ),
                    recommendation=(
                        "Reduce to ≤5, or introduce visual hierarchy "
                        "(primary action, grouping, progressive disclosure) so "
                        "the choices stop being weighted equally."
                    ),
                    metric={"n": n, "ceiling": HICK_EQUAL_WEIGHT_CEILING},
                )
            )
    return findings


# ============================================================================
# Check 3 — Gestalt proximity
# ============================================================================


def _group_bbox(members: list[Element]) -> tuple[float, float, float, float]:
    """Axis-aligned bounding box covering every member of a group."""
    x_min = min(m.x for m in members)
    y_min = min(m.y for m in members)
    x_max = max(m.x + m.w for m in members)
    y_max = max(m.y + m.h for m in members)
    return x_min, y_min, x_max, y_max


def _bbox_contains(outer: tuple[float, float, float, float],
                   inner: tuple[float, float, float, float]) -> bool:
    """True when `inner` lies entirely inside `outer` (≥0.5dp tolerance)."""
    tol = 0.5
    return (outer[0] - tol <= inner[0]
            and outer[1] - tol <= inner[1]
            and outer[2] + tol >= inner[2]
            and outer[3] + tol >= inner[3])


def _edge_gap(a: Element, b: Element) -> float:
    """Shortest distance between the two bounding boxes (0 when they touch
    or overlap). Proximity is perceived between edges, not centres."""
    dx = max(0.0, max(a.x, b.x) - min(a.x + a.w, b.x + b.w))
    dy = max(0.0, max(a.y, b.y) - min(a.y + a.h, b.y + b.h))
    return math.hypot(dx, dy)


def _largest_internal_gap(members: list[Element]) -> float:
    """Largest nearest-neighbour edge gap inside a group: the widest gap a
    member has to its closest group mate. A group reads as one when this
    gap is smaller than the gap to any other group."""
    return max(
        min(_edge_gap(a, b) for b in members if b is not a)
        for a in members
    )


def _check_gestalt_proximity(layout: Layout) -> list[Finding]:
    """For each pair of groups, the smallest distance between groups must be
    larger than the largest distance within either group. Otherwise the user
    cannot tell where one group ends and the next begins.

    0.2.1 nested-container fix: Figma frames are deeply hierarchical
    (`header` → `container` → `subheader` → `calculator` → …). The
    naïve pairwise distance check treated nested containers as siblings
    and produced ~200 false-positive findings on a single
    screen. We now skip pairs where one group's bbox fully contains the
    other — those aren't competing groups, they're nesting levels. The
    eye reads them as a single hierarchy, not a Gestalt conflict.
    """
    groups: dict[str, list[Element]] = {}
    for el in layout.elements:
        if el.group:
            groups.setdefault(el.group, []).append(el)

    findings: list[Finding] = []
    group_keys = [k for k, v in groups.items() if len(v) >= 2]

    # Pre-compute bboxes once.
    bboxes = {k: _group_bbox(groups[k]) for k in group_keys}

    intra = {k: _largest_internal_gap(groups[k]) for k in group_keys}

    for i, g1 in enumerate(group_keys):
        members1 = groups[g1]
        bbox1 = bboxes[g1]
        for g2 in group_keys[i + 1 :]:
            members2 = groups[g2]
            bbox2 = bboxes[g2]
            # The pair separates only if the gap between them beats the
            # loosest of the two groups.
            loose = g1 if intra[g1] >= intra[g2] else g2
            max_intra = intra[loose]
            # Nested containers — skip. One group's bbox contains the
            # other ⇒ the inner group is a sub-structure of the outer,
            # not a competing peer. The naïve distance check would flag
            # every level of a Scaffold > Column > Card hierarchy.
            if _bbox_contains(bbox1, bbox2) or _bbox_contains(bbox2, bbox1):
                continue
            min_inter = min(_edge_gap(a, b) for a in members1 for b in members2)
            if min_inter <= max_intra:
                findings.append(
                    Finding(
                        check="gestalt_proximity_violation",
                        severity="medium",
                        confidence=layout.source,
                        elements=tuple(m.id for m in members1 + members2),
                        message=(
                            f"Groups '{g1}' and '{g2}' fail Gestalt proximity: "
                            f"the gap between the groups "
                            f"({min_inter:.0f}{layout.screen.unit}) is not larger "
                            f"than the largest gap inside group '{loose}' "
                            f"({max_intra:.0f}{layout.screen.unit}). "
                            f"The eye will read them as one group."
                        ),
                        recommendation=(
                            "Increase the spacing between groups so the gap is "
                            "visibly larger than any internal gap, or merge the "
                            "groups if they belong together."
                        ),
                        metric={"min_inter": min_inter, "max_intra": max_intra},
                    )
                )
    return findings


# ============================================================================
# Check 4 — Reach (discrete rules, not a "law")
# ============================================================================


def _check_reach(layout: Layout) -> list[Finding]:
    findings: list[Finding] = []
    sw = layout.screen.width
    sh = layout.screen.height
    top_corner_y = sh * TOP_CORNER_HEIGHT_FRACTION
    primary_min_y = sh * PRIMARY_PREFERRED_BOTTOM_FRACTION
    left_corner_x = sw * SIDE_CORNER_WIDTH_FRACTION
    right_corner_x = sw * (1 - SIDE_CORNER_WIDTH_FRACTION)

    for el in layout.elements:
        if el.weight != "primary" or not el.is_interactive():
            continue

        # Top corner = critical: hardest area to reach single-handed regardless
        # of grip size.
        in_top = el.cy <= top_corner_y
        in_corner_x = el.cx <= left_corner_x or el.cx >= right_corner_x
        if in_top and in_corner_x:
            findings.append(
                Finding(
                    check="reach_primary_in_top_corner",
                    severity="high",
                    confidence=layout.source,
                    elements=(el.id,),
                    message=(
                        f"Primary action '{el.id}' is in a top corner "
                        f"(x={el.cx:.0f}, y={el.cy:.0f}), the hardest area to "
                        f"reach one-handed on any modern phone size."
                    ),
                    recommendation=(
                        "Move primary actions into the bottom half of the "
                        "screen, ideally bottom-centre or within a bottom bar. "
                        "Top corners are acceptable for low-frequency actions "
                        "(close, settings, more)."
                    ),
                    metric={"x": el.cx, "y": el.cy},
                )
            )
            continue

        # Primary above mid-screen is a soft signal, not critical.
        if el.cy < primary_min_y:
            findings.append(
                Finding(
                    check="reach_primary_above_midline",
                    severity="low",
                    confidence=layout.source,
                    elements=(el.id,),
                    message=(
                        f"Primary action '{el.id}' sits above the screen "
                        f"midline (y={el.cy:.0f}, midline={primary_min_y:.0f})."
                    ),
                    recommendation=(
                        "On phones, primary actions are easier to reach in the "
                        "bottom half. Above the midline is fine for sparse "
                        "screens, but reconsider if the user will trigger this "
                        "action frequently."
                    ),
                    metric={"y": el.cy, "midline": primary_min_y},
                )
            )

    return findings


# ============================================================================
# Entry point
# ============================================================================


def _is_large_text(el: Element) -> bool | None:
    """WCAG large text (>=24, or >=18.66 at weight >=700); None if size unknown."""
    if el.font_size is None:
        return None
    bold = el.font_weight is not None and el.font_weight >= 700
    return el.font_size >= 24 or (bold and el.font_size >= 18.66)


def _check_color_contrast(layout: Layout) -> list[Finding]:
    """For every `text` element with both `fg` and `bg` populated,
    run the WCAG AA luminance contrast check for its text size.

    0.2.2: this is the bridge between layout data (lumo-figma render)
    and the WCAG tool. Without it, design audit catches geometry but
    misses unreadable text — and unreadable text is the most common
    actionable a11y defect a designer can fix.

    Reports WCAG AA failures only (high). AAA is an enhanced level, not a
    defect bar: dogfood on a real design system flagged every
    secondary grey (5.1:1) as a finding. Use `lumo-wcag check --level AAA`
    when a team targets AAA explicitly.
    """
    findings: list[Finding] = []
    for el in layout.elements:
        if el.role != "text":
            continue
        if not el.fg or not el.bg:
            continue
        # WCAG large text = 18pt (24px) or 14pt (18.66px) bold, 3:1 instead
        # of 4.5:1. Unknown size: report only what fails at any size (3:1),
        # never guess "normal" — that flagged every large grey heading.
        size: Literal["normal", "large"] = "large" if _is_large_text(el) is not False else "normal"
        aa = check_pair(el.fg, el.bg, "AA", size)
        if aa.passes:
            continue
        required = 3.0 if size == "large" else 4.5
        findings.append(Finding(
            check="fitts_color_contrast",
            severity="high",
            confidence=layout.source,
            elements=(el.id,),
            message=(
                f"Text element '{el.id}' has {aa.ratio:.2f}:1 contrast "
                f"between {el.fg} on {el.bg} — fails WCAG AA "
                f"(needs ≥{required:g}:1)."
            ),
            recommendation=(
                "Darken the foreground, lighten the background, or run "
                "`lumo-wcag fix --fg "
                f"'{el.fg}' --bg '{el.bg}'` for an auto-correction that "
                "preserves hue and chroma (OKLCH-based)."
            ),
            metric={"ratio": aa.ratio, "required": required},
        ))
    return findings


def check_layout(layout: Layout) -> ReportSummary:
    findings: list[Finding] = []
    findings.extend(_check_tap_target(layout))
    findings.extend(_check_fitts(layout))
    findings.extend(_check_hick(layout))
    findings.extend(_check_gestalt_proximity(layout))
    findings.extend(_check_reach(layout))
    findings.extend(_check_color_contrast(layout))

    severity_order: dict[Severity, int] = {
        "critical": 0,
        "high": 1,
        "medium": 2,
        "low": 3,
        "info": 4,
    }
    findings.sort(key=lambda f: (severity_order[f.severity], f.check))

    return ReportSummary(findings=tuple(findings), source=layout.source)
