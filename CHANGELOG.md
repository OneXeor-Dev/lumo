# Changelog

All notable changes to Lumo are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and Lumo adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.5] — 2026-12-01

### Changed

- **Layouts must say their platform.** A layout JSON without
  `screen.unit` (`pt` iOS / `dp` Android) is rejected with a clear error
  in `lumo-theory`, `lumo-parity` and MCP, instead of silently checking it
  as Android (48dp minimum). `lumo-theory --platform ios|android` still
  supplies it.

## [0.2.4] — 2026-12-01

### Changed

- **`lumo-figma render --unit` is required** (CLI and MCP). A frame width
  does not tell the platform; the old `dp` default checked iOS frames
  against the 48dp Material minimum.
- **Figma tap targets carry `hit_w` / `hit_h`** = their own frame, the
  designed touch area. Tap-target findings on Figma layouts are now
  definite (high) instead of "verify the touch container in code".
- **Size no longer decides a role.** The 32dp gate is gone: a small layer
  named like a button is a button and is reported when too small; a
  glyph inside a button is still part of that button.
- **Inputs need `input` as a word or a TextField component** — any name
  containing "field" (e.g. "Info field label") was an input.
- **One list of interactive roles** shared by the Figma renderer and the
  theory checks.

### Fixed

- **`lumo-spec`:** a reply cut at `max_tokens` or refused is reported as
  such and not retried; a tool call without a `findings` list is an error
  (it used to read as "layout satisfies spec").
- **Role keywords at the end of a name** (`Tab`, `Search Input`) now match
  (layer and component names were joined with a space that broke anchors).
- **npm package metadata:** `bin` path and `repository.url` in the form
  npm expects (no publish-time auto-corrections).

## [0.2.3] — 2026-12-01

### Added

- **Design dogfood fixes (0.2.3).** `lumo-figma render` + `lumo-theory`
  on 15 frames of a design-system Figma file produced 457 findings
  and none were real defects. Each cause is fixed with a regression test;
  the same frames (rendered with `--unit pt`) now give 4 "verify the
  touch container" findings.
  - Render: an INSTANCE is a tap target only with an interactive keyword
    in its layer or main component (set) name; layers inside a target are
    not targets (one button was counted three times); `tab bar` / `nav
    bar` / `bottom nav` are containers, not items; `list item` / `cell` →
    `list_item`; icon-font TEXT (Material Symbols) → `icon`.
  - Render: Figma layer structure is no longer emitted as `group` (it is
    how the file is organised, not what the eye groups); elements carry
    `container` instead (unique per frame, `_2` / `_3` on repeated names).
    TEXT elements carry `text`, `font_size`, `font_weight`. `screen.unit`
    is `dp` unless `--unit` is given — a frame width does not tell the
    platform.
  - Theory: contrast reports WCAG AA failures only (AAA is not a defect
    bar) and uses the text size (3:1 for large text); with unknown size
    it reports only what fails at any size. Hick counts buttons / tabs /
    nav items, not list rows, scoped by `group` or else `container`.
    Gestalt compares edge gaps (largest internal gap of the looser group
    vs the gap between groups) and reads only `group`.
  - One layout parser for the theory and parity CLIs and both MCP tools:
    MCP used to drop `fg` / `bg` and `hit_w` / `hit_h`, so contrast never
    ran through MCP.
- **`lumo-spec` works with current models and SDKs.** No `temperature`
  (removed in `anthropic` 2.x, rejected by current models) and no forced
  `tool_choice` (400 on current models): the tool is `strict` and the
  prompt requires the call. Default model `claude-haiku-5-5`.

- **`lumo-spec` — Phase 1 (Markdown source + LLM round-trip).** First
  step toward the 0.3.0 spec-vs-design check (design:
  `docs/design/spec-check/`). Answers *"does the layout satisfy the
  product spec?"* — the gap between `lumo-theory` ("is it well-built?")
  and `lumo-source` ("does code match the design tokens?"). This phase
  ships the end-to-end pipeline against a local Markdown spec:

  ```bash
  lumo-spec check --layout screen.json --spec ./prd.md
  lumo-spec check --layout screen.json --spec ./prd.md --json
  ```

  Honesty contract enforced in code, not just prompt:
  - `source` is always `"llm-derived"` — never `measured`/`ast-resolved`.
  - Every finding carries `confidence ∈ {high, medium, low}` and a
    verbatim `evidence` quote. A post-LLM validator drops any finding
    whose evidence is not a substring of the fetched spec (fabricated-
    quote guard), with a stderr warning when it fires.
  - Hard 32k-char spec cap (placeholder pending dogfood) — fails fast,
    **never silent-truncates**.
  - Structured output via a single forced `emit_findings` tool — locked
    finding-id / severity / confidence enums, no free-form JSON parsing.
  - `temperature=0`; system prompt marked `cache_control: ephemeral`.
  - Exact model id recorded in every report.
  - Record/replay shim (`lumo.spec.replay`) so the test suite runs with
    no network and no API key; cassettes are version-controlled so model
    drift shows as a visible diff.

  Confluence (`--source confluence`), Jira (`--source jira`), URL
  inference, and the MCP wrapper are parsed/stubbed but ship in Phases
  2–5. `anthropic` is an optional extra (`pip install lumo-mobile[spec]`),
  imported lazily — the core install stays lean and CI never needs it.

- **`fitts_undersized_target` now distinguishes touch container from visible glyph.**
  Element schema gains optional `hit_w` / `hit_h` fields. When declared,
  the tap-target check uses the hit area instead of `w` / `h`. When the
  hit area is unknown (e.g. auditing a Figma frame), the check still fires
  but at MEDIUM severity worded as "verify the touch container in code" —
  Compose `IconButton` and SwiftUI `Button` already wrap their content in
  a compliant hit area by default, so a small visible glyph is not
  automatically a defect. Eliminates a class of false positives that
  triggered on every Material `IconButton` with a 24dp glyph.
- **SKILL.md → Optical Alignment section.** Documents the theory behind
  why asymmetric icons (pencil, arrow, play, magnifier) have visual
  centres offset from their geometric centres, with references to
  Apple HIG SF Symbols, Material Iconography, and Müller-Brockmann.
  Explains why Lumo intentionally does not ship an automated
  optical-centre check (high false-positive rate without per-icon
  optical-grid metadata).
- **SKILL.md → Icon + label tautology** as an inline rule the model
  applies during reviews. An icon paired with the bare action verb it
  already encodes is a polish failure; the rule recommends icon-only,
  label-only, or both-with-optical-correction. Deliberately a model-
  applied rule rather than a code check — automated tautology detection
  needs a per-locale vocabulary that is expensive to maintain and
  produces low-severity findings.

### Changed

- **MCP: `lumo_spec_check`** exposes `lumo-spec` (Markdown spec text in,
  same JSON envelope as the CLI). The MCP server now registers 12 tools.
- **`mcp` pinned to `<2`.** `mcp` 2.x renamed `FastMCP`; a fresh
  install of 0.2.2 pulls 2.x and `lumo-mcp` fails to import.
- **SKILL.md → Touch targets section** clarified: the 48dp / 44pt
  minimum is for the *touch container*, not the visible glyph.
  Previous wording conflated the two and could be read as flagging
  every Material `IconButton` whose visible icon is 24dp.
- **Phase 2 roadmap restructured (2026-05-25).** Reordered around
  success criteria *"Lumo should explain in detail why a design fails
  Tier 1, and whether the code matches the design"*. New sequence:
  `lumo-spec` (0.3.0) → `lumo-tier` (0.4.0) → `lumo-component` (0.4.0)
  → multi-file AST resolution (0.5.0, deprioritised) → `rules_search`
  → `audit_html`. Rationale: opening new finding categories
  (requirements, polish scoring, component reinvention) moves Lumo
  toward the success criteria first; multi-file improves precision
  of an already-working tool and lands after the new categories are
  stable.

### Added (planned, design pending)

- **`lumo-tier` — Tier-1 polish composite score.** Nine deterministic
  sub-metrics (typography discipline, spacing rhythm, palette economy,
  consistency, symmetry, hierarchy clarity, gestalt grouping,
  guideline conformance, radius consistency) → weighted score 0–100
  → tier bucket. No reference apps, no LLM — every point lost has a
  measurable cause.
- **`lumo-component` — reinvented-components detector.** AST pattern
  match for primitives that rebuild platform components (Compose
  `Surface { Row { Icon; Text } }` with `clickable` → "use
  `ListItem`"; SwiftUI custom `Rectangle().fill(…)` toggle → "use
  `Toggle`"). Config-driven via `platform_guidelines` (`material3` /
  `material2` / `hig` / `custom`) and `component_library`
  (`platform` / `mixed` / `custom`) with `allowed_reinvention`
  whitelist for intended business composites.

## [0.2.2] — 2026-05-22

Color contrast is now a first-class lumo-theory finding. Until this
release `lumo-figma render` ignored fills, so the cognitive-science
audit caught geometry (tap target, Fitts, Hick, Gestalt, reach) but
missed the single most actionable a11y defect a designer can fix:
unreadable text. 0.2.2 closes that loop.

### Added

- **Figma fill extraction.** `lumo-figma render` now reads each
  node's `fills` array and records:
    - `fg` = the element's own solid fill (typically used for `TEXT`
      nodes).
    - `bg` = the nearest filled ancestor's solid fill (the surface
      the element sits on).

  Only `SOLID` fills with effective alpha ≥ 0.5 are captured. Gradients
  and image fills resolve to `None` — the honesty rule: if the
  surface is non-uniform, lumo refuses to fake a single colour and
  the contrast check politely skips. Hex colours are emitted as
  uppercase `#RRGGBB`.

- **`fitts_color_contrast` check in `lumo-theory`.** For every `text`
  element with both `fg` and `bg` populated, runs WCAG luminance
  contrast (via `lumo.wcag.core.check_pair`) against AA + AAA at
  the stricter "normal" size threshold:
    - **high** — fails WCAG AA (<4.5:1). The bar most teams hold
      themselves to; surfaces as a real defect.
    - **medium** — passes AA but fails AAA (≥4.5:1, <7.0:1).
      Acceptable, but tighter is better for primary content.
    - Passing AAA → silent.

  The recommendation includes the exact `lumo-wcag fix --fg … --bg …`
  invocation that auto-corrects the pair in OKLCH space.

### Notes

- **Dogfood delta on a calculator frame (`--platform android`):**
    - HIGH: 5 → **12** (+7 new `fitts_color_contrast` findings).
      A brand green on white at 3.43:1 fails WCAG AA across all 5
      amount labels. Two white CTA labels on a brand orange also
      fail AA.
    - MEDIUM: 137 → **140** (+3 AAA-fails for `descr*` / `initial`).
    - Total: 142 → 152.

- **Test suite: 276 → 287** (+5 fill-extraction + 6 contrast-check).
  mypy strict clean (25 modules, unchanged).
- Phase 3 multi-file AST resolution still next on roadmap (0.3.0).

## [0.2.1] — 2026-05-22

Dogfood-driven patch on 0.2.0. Ran `lumo-figma render` + `lumo-theory
check` on a real calculator design and
surfaced three signal-quality problems:

1. **Role heuristic over-classified `button*` layer names** — 5 of 7
   HIGH findings on the dogfood frame were false positives where the
   layer name contained "button" but the element was a 16dp decoration
   or a 32dp wrapper.
2. **Gestalt proximity false-positives in nested hierarchies** —
   207 MEDIUM findings, most pairing an outer container with one of
   its own descendants. The eye reads them as nesting, not as
   competing peers.
3. **No platform override on the tap-target rule** — the calculator's
   44dp value fields are fine on iOS (HIG 44pt) but undersized on
   Android (Material 48dp). Lumo had no way to say "audit this Figma
   as iOS."

Plus one new feature surfaced from the same dogfood: annotated PNGs
are dramatically more useful than JSON for design conversations —
shipping that as a first-class subcommand.

### Added

- **`lumo-figma annotate` subcommand.** Overlays lumo-theory findings
  on a Figma frame PNG and writes the result to disk. End-to-end:

  ```bash
  lumo-figma render --url <figma> --json > screen.json
  lumo-theory check --layout screen.json --json > findings.json
  lumo-figma annotate \
    --url <figma> --layout screen.json --findings findings.json \
    --out annotated.png
  ```

  Auto-fetches the PNG via `/v1/images?ids=&scale=2&format=png` when
  `--png-in` is omitted. Default draws CRITICAL + HIGH severities;
  pass `--severity medium` (repeatable) to widen. Severity-coloured
  translucent boxes + numbered badges; multiple findings on the same
  element collapse to one box.

  Pillow is a new optional dep — install via `pip install
  'lumo-mobile[viz]'`. The annotate subcommand surfaces a clear
  install hint if Pillow isn't present; the core render / theory /
  diff pipeline stays Pillow-free.

- **`lumo.figma.core.fetch_node_image_url` / `download_node_image`** —
  public API for the PNG fetch. Two round trips (Figma → S3 URL → PNG
  bytes). Useful in scripts that want to do their own annotation.

- **`lumo-theory check --platform ios|android`** — overrides the
  layout JSON's `screen.unit` before running the checks. `ios` →
  `pt` → 44pt tap-target minimum (Apple HIG). `android` → `dp` →
  48dp (Material). Without the flag we trust the JSON. Coordinates
  are NOT scaled — dp and pt are physically equal on screen, only
  the unit label changes.

### Changed

- **Tightened role heuristic in `lumo-figma render`.** Two new rules
  for classifying a node as `primary_action`:
    - Must be an `INSTANCE` (real component), OR have an exact
      `btn_*` / `button_*` prefix. Loose `*button*` substring no
      longer matches.
    - Shorter side ≥ 32dp. Anything smaller is decorative — even the
      most permissive platform tap-target minimum is 44pt iOS.
  Borderline 44dp elements are still flagged (that's the iOS HIG min,
  the real design bug); 16–24dp decorations no longer trip Fitts.

- **Gestalt proximity now skips nested-container pairs.** When one
  group's bbox fully contains the other's (with 0.5dp tolerance),
  they're treated as a nesting hierarchy, not as competing peers.
  Real-world dogfood reduction: 207 → 137 MEDIUM findings on the
  dogfood frame, all the removed ones being Scaffold → Card →
  Section nesting artefacts.

### Notes

- **Dogfood delta on the calculator frame:**
    - HIGH (Fitts): 7 → **5** (-29%). Removed: 3 false-positive
      "button*" decorations at 16/24/24dp. Surviving: 2 real bugs
      (value_field at 44dp on Android), 1 borderline (32dp wrapper).
      With `--platform ios`: drops to **3** (44dp is fine on HIG).
    - MEDIUM (gestalt): 207 → **137** (-34%). Removed: nested
      container pairs.
    - Total: 214 → 142 (-34%).

- **Test suite: 269 → 276** (+5 role-heuristic + 2 gestalt-nesting).
  mypy strict clean (24 → 25 modules after adding `annotate.py`).
- Phase 3 multi-file AST resolution still next on roadmap (0.3.0).

## [0.2.0] — 2026-05-18

Lumo can now audit the **design itself** — not just the code. New
subcommand `lumo-figma render` hits Figma's REST API, walks a frame
subtree, and emits the same Lumo layout JSON the cognitive-science
tools (`lumo-theory`, `lumo-parity`) already consume. Every element
carries `source: "measured"` because Figma's `absoluteBoundingBox` IS
the rendered coordinate after Auto-Layout and constraints resolve —
the highest-trust label in the honesty hierarchy.

This unlocks design audit **before any code ships**: open a Figma
frame, run `lumo-figma render --url … | lumo-theory check`, get
Fitts / Hick / Gestalt / reach findings on the design. No hand-built
layout JSON, no LLM-guessed coordinates, no snapshot test required.

### Added

- **`lumo-figma render` subcommand.** Hits
  `/v1/files/{file_key}/nodes?ids={node_id}` (one round trip per
  render), walks the document tree, normalises coordinates to the
  root frame's origin, and produces a Lumo layout JSON with
  `source: "measured"` per element.

  - **CLI:** `lumo-figma render --file-key X --node-id Y` or
    `--url <figma-url>` (auto-parses file key + node id). Optional
    `--screen-width` / `--screen-height` clamps when the Figma frame
    is not at production resolution. `--json` / `--out f.json` mirror
    the other render tools.
  - **Public API:** `lumo.figma.core.fetch_node_layout(file_key,
    node_id, ...) -> RenderReport`. Returns the same dataclass
    `render_compose` / `render_swiftui` produce.
  - **MCP tool:** `lumo_figma_render(file_key, node_id, ...)`.
    Brings MCP function count to 11.

  Element IDs are sanitised layer names (`"Btn / Continue"` →
  `btn_continue`). Frame names become `group` hints
  (`"Bottom Nav"` → `bottom_nav` on every child). Role heuristics
  from name prefix:
    - `btn_*` / `*Button*` / `INSTANCE` containing "btn" → `primary_action`
    - `nav_*` / `bottom_nav` / `tab_bar` → `nav_item`
    - `icon_*` / square `VECTOR` → `icon`
    - `input_*` / `*field*` → `input`
    - TEXT → `text`; RECTANGLE / VECTOR / ELLIPSE → `image`;
      otherwise → `decorative`.

  Honesty rules locked:
    - `source: "measured"` per element (Figma's bbox IS measurement).
    - Hidden layers (`visible: false`) are skipped — they don't ship.
    - Nodes without `absoluteBoundingBox` (auto-layout placeholders
      Figma hasn't measured yet) are skipped, not faked. Children
      with their own bbox are still walked.
    - Auth via `FIGMA_TOKEN` env, never CLI flag — same convention as
      `lumo-figma diff`.

  Full design: [docs/design/figma-render.md](./docs/design/figma-render.md).

- **Honesty hierarchy now has four labels in the type system.**
  `Element.source` accepts `measured` | `ast-resolved` |
  `ast-unresolved` | `code-estimated` | `description-estimated`. The
  top-level `RenderReport.source` picks the most-trustworthy label
  present across elements (so a Figma render reports `"measured"`,
  a Compose render reports `"ast-resolved"`, a mixed audit reports
  the better of the two).

### Changed

- **`lumo-figma` CLI gained the `render` subcommand** alongside the
  existing `diff`. Backward compatible — `diff` invocations work
  unchanged.
- **Multi-file AST resolution slipped to 0.3.0.** It was the original
  0.2.0 plan; design at
  `docs/design/multi-file-resolution/` is unchanged. `lumo-figma render`
  shipped first because (a) it's smaller, (b) it solves a real
  use case (design audit) teams can run today, (c) it makes Lumo
  useful WITHOUT code, broadening the audience.

### Notes

- Behaviour-only release of the existing CLIs. No regressions
  expected — `lumo-render compose/swiftui` and every other tool work
  unchanged.
- Test suite: 249 → **269** (+20 figma render tests covering payload
  parsing, coordinate translation, role heuristics, layer-id
  sanitisation, hidden / null-bbox handling, screen-size override,
  MCP wrapper-parity, dash-to-colon node id normalisation, error
  paths). mypy strict clean.
- Roadmap item 6 now describes `lumo-figma` as a two-subcommand tool
  (`diff` shipped 0.0.8, `render` shipped 0.2.0).
- This is the first time Lumo's audit aperture extends to artefacts
  the engineer didn't write — the dev gets to find design problems
  before they're committed to code.

## [0.1.2] — 2026-05-18

Coverage patch driven by a dogfood run against 18 sample
screens (10 Compose,
8 SwiftUI). Initial coverage was 21.2% — most unresolved entries were
either (a) standard library composables the evaluator simply didn't
know yet, (b) false positives from over-eager AST traversal, or (c)
side-effect calls with no visual presence being surfaced as "unknown".

### Fixed

- **False-positive call detection.** The 0.1.1 evaluator treated every
  `call_expression` in a function body as a composable candidate.
  Property accessors (`state.value.let { … }`) and scope functions
  (`.let`, `.run`, `.apply`) produced phantom "unknown composable"
  entries like `let`, `Children`, even raw identifier accessors.
  Added `_is_composable_candidate_call` heuristic: only innermost
  `identifier` callees starting with uppercase are candidates. Scope
  functions and property chains are silently skipped — they cannot
  contribute layout statically anyway.
- **No-layout side effects skipped silently.** `LaunchedEffect`,
  `SideEffect`, `DisposableEffect`, `remember`, `rememberCoroutineScope`
  are platform composables with no visual presence. Used to surface as
  "unknown composable" noise; now consumed silently.

### Added

- **Scaffold and Material 3 scaffold variants.** `Scaffold`,
  `BottomSheetScaffold`, `ModalBottomSheetLayout` render their trailing
  lambda content as a Column. Named-arg lambdas (`topBar` / `bottomBar`
  / `floatingActionButton`) are out of scope for v1 and silently
  skipped — content area is where 95% of the screen lives.
- **Theme wrappers as layout passthrough.** `MaterialTheme { … }`,
  `AppTheme { … }`, any `*Theme { … }` (heuristic on the suffix), and
  custom theme wrappers like `BrandTheme` / `CardTheme` are
  rendered as passthrough — their trailing lambda children render in
  the parent's ctx directly, no offset / size change.
- **LazyColumn / LazyRow** treated as Column / Row for static
  analysis. `item { … }` and `items(N) { it -> … }` DSL builders are
  recognized and their trailing lambdas walked. We don't expand `items(N)`
  N times (variable count is outside static AST) — one item renders.
- **Decompose / nav hosts surface a distinct reason.** `Children`,
  `ChildStack`, `ChildSlot`, `ChildOverlay`, `ChildPages`, `NavHost`
  produce a single `ast-unresolved` element with role `nav_host` and
  a reason explaining that they render a runtime stack — not a generic
  "unknown composable: Children".
- **Material 3 atoms.** `HorizontalDivider` (full-width, 1dp default),
  `VerticalDivider`, `Divider` (M2 alias), `TopAppBar` /
  `CenterAlignedTopAppBar` / `LargeTopAppBar` / `MediumTopAppBar` /
  `BottomAppBar` (64dp default), `NavigationBar` / `NavigationRail`
  (80dp default), `ListItem` (56dp default). All accept `Modifier` and
  size override.
- **SwiftUI containers expanded.** `ScrollView`, `ScrollViewReader`,
  `GeometryReader`, `NavigationView`, `NavigationStack`,
  `NavigationSplitView` render as passthrough (no layout change,
  children stack vertically inside). `LazyVStack` → VStack,
  `LazyHStack` → HStack, `List` / `Form` / `Section` → vertical stack.

### Changed

- The `_lambda_calls` helper now also applies the
  `_is_composable_candidate_call` filter, so scope-function lambdas in
  trailing-closure position don't leak phantom children.

### Notes

- **Dogfood coverage: 21.2% → 28.6% on 18 sample screens.** Better,
  but a long way from the 60–80% target I floated in earlier planning
  notes. The remaining unresolved entries on these screens are
  **app-specific custom composables / views** — `SettingsBlockView`,
  `OtpTimerSection`, `IncomeFieldsView`, etc. — defined
  in other files of the same project. The evaluator only reads ONE
  source file; it cannot resolve composables that live elsewhere.
  Honest limitation, not a bug.
- **The path to higher coverage on real projects is multi-file AST
  resolution** (read the whole module, treat in-project composables as
  containers whose bodies we know). That's a 0.3.0 / 0.4.0 effort and
  needs its own design doc. For now, lumo-render is best on screens
  that compose mostly from standard library widgets (Material 3 / HIG)
  — exactly what the test suite covers and exactly where the value
  lands cleanly.
- Test suite: 237 → **249** (+8 Compose tests for Scaffold / Theme /
  Lazy / divider / app-bar / scope-function filter / property-access
  filter, +4 SwiftUI tests for ScrollView / NavigationStack / List /
  LazyVStack). 100% pass, mypy strict clean.
- The Phase 4 section in ROADMAP now documents the **3-tier accuracy
  hierarchy** (`lumo-render` → `snapshot_input` → `lumo-build`). The
  latter — LLM-driven runtime build + Paparazzi/XCUITest evaluation —
  is documented as a future option but explicitly NOT a 0.x.y target.

## [0.1.1] — 2026-05-18

Documentation + MCP completeness patch. 0.1.0 shipped `lumo-render`
but missed two related surfaces — the skill (so AI clients couldn't
discover or call the tool from a natural-language request) and the
MCP server (so MCP-aware clients like Cursor / Continue / Aider could
not call render at all). This release fixes both.

### Added

- **MCP wrappers for `lumo_render_compose` and `lumo_render_swiftui`.**
  The MCP server now registers all 10 functions; the render wrappers
  return the same Lumo layout JSON the CLI produces, with per-element
  `ast-resolved` / `ast-unresolved` labels intact. AI clients can now
  pair Android + iOS rendering in a single tool-call sequence and
  feed the results straight to `lumo_parity_diff` without any manual
  coordinate work.
- **`### lumo-render` section in `skill/SKILL.md`** — full purpose,
  when-to-invoke, CLI signatures for both subcommands, honesty
  hierarchy explanation, worked examples for Compose and SwiftUI
  side-by-side showing matching topology, and an honest unresolved
  example proving the tool never invents coordinates.
- **Decision Tree rows** for "I have a Compose / SwiftUI file but no
  snapshot tests — give me real coordinates" and an updated
  render-first preference on the screen-review / parity / Fitts rows.

### Changed

- **Honesty hierarchy in the skill bumped to four labels.** The
  `lumo-theory` schema doc now lists `measured > ast-resolved >
  code-estimated > description-estimated` and explicitly recommends
  `lumo-render` over hand-translation for stronger downstream output.
- **Stale reference cleaned up.** `lumo-source`'s "What this tool does
  not do" section called `lumo-audit` "upcoming" — `lumo-audit` shipped
  in v0.0.7, six releases ago.
- **MCP server module docstring** now lists every registered tool by
  name instead of claiming "three tools (WCAG, theory, parity)".
- **README tool table** gains a row for `lumo-render` and the MCP
  function list is now complete (was missing render functions).

### Notes

- Behaviour-only release: the Python API surface is unchanged, the CLI
  flags are unchanged, the layout JSON schema is unchanged. Upgrading
  is safe. The MCP surface DID grow (two new tool names), but that's
  purely additive — existing MCP integrations are not affected.
- Test suite: 231 → **237** (added 6 MCP tests: registration assertion
  expanded to include the two new tools, four wrapper-parity tests
  covering happy path / ast-unresolved / cross-platform topology
  match / target kwarg). 100% pass.

## [0.1.0] — 2026-05-18

**First minor release.** Up to 0.0.9 every release was a patch bump,
which understated the scope — `lumo-source`, `lumo-audit`, `lumo-figma`
were each genuine new features that deserved a minor under strict
semver. We deferred the jump until there was a clear inflection point,
and `lumo-render` is it: a new tool, a new module surface, a new
honesty label slot, and the first cross-platform parity contract
between Compose and SwiftUI render paths. From here on, new tools and
new public APIs bump minor; bugfixes bump patch. (We jumped 0.0.10 →
0.1.0 deliberately — 0.0.10 was the local working version that became
0.1.0 at publish time.)

The biggest gap in Lumo's accuracy story was the **layout JSON input**
the cognitive-science tools (`lumo-theory`, `lumo-parity`) consume:
without a snapshot test you had to either hand-build coordinates or ask
the LLM to guess from code. Either way, the input was a guess — making
the deterministic Fitts / Hick / Gestalt checks downstream less honest
than the math suggested.

This release adds **`lumo-render`** — an AST-driven layout evaluator
that produces measured-like coordinates from Compose source, with no
build, no app run, no snapshot test, no LLM step. The result is a fourth
honesty label between `measured` and `code-estimated`:

```
measured > ast-resolved > code-estimated > description-estimated
```

### Added

- **`lumo-render` — AST layout evaluator for Compose AND SwiftUI.**
  Walks the same tree-sitter AST `lumo-source` already uses, but instead
  of running drift checks it *evaluates* the layout: an offset-stack
  interpreter produces `(x, y, w, h)` for every element that can be
  derived statically. Both platforms share the same evaluator core; only
  the parsing front-end and the per-platform view / modifier tables
  differ. Output is the same Lumo layout JSON `lumo-theory` and
  `lumo-parity` already consume.

  **Compose (`render_compose`):**
    - Containers: `Column`, `Row`, `Box`, `Card`, `Surface`.
    - Atoms: `Text`, `Button` (and outlined / text / elevated / tonal
      variants), `IconButton` (and filled / tonal / outlined variants),
      `Icon`, `Image`, `FloatingActionButton` (and small / large /
      extended), `Spacer`.
    - Modifiers: `padding(N.dp)` in every form (uniform / named
      horizontal+vertical / individual sides), `size` / `width` /
      `height`, `fillMaxWidth` / `fillMaxHeight` / `fillMaxSize`,
      `offset(x, y)`, `weight(N)` (two-pass), `wrapContentSize`,
      `testTag("id")`.

  **SwiftUI (`render_swiftui`):**
    - Containers: `VStack`, `HStack`, `ZStack`, `Group`.
    - Atoms: `Text`, `Button`, `Image`, `Label`, `Spacer`, `Rectangle`,
      `Circle`, `RoundedRectangle`, `Divider`, `Toggle`,
      `NavigationLink`, `Link`.
    - Modifiers: `.padding()` in every form (no-arg / single value /
      edge + value covering `.horizontal` / `.vertical` / `.leading` /
      `.trailing` / `.top` / `.bottom` / `.all`), `.frame(width:height:)`,
      `.frame(maxWidth: .infinity)` as fill-max marker,
      `.offset(x:y:)`, `.accessibilityIdentifier("id")`.
    - `Spacer()` with no `.frame` acts as axis-flex inside an HStack /
      VStack — same two-pass allocation as Compose's `weight(N)`.
    - Apple HIG defaults baked in: 44 pt minimum tap target for
      `Button` / `NavigationLink` / `Toggle`, 24 pt for `Image`.

  **Cross-platform parity** — the SwiftUI evaluator emits the same
  schema as Compose, so a `parity_diff` can consume both directly. The
  test suite includes a sanity case proving the same logical screen
  expressed in Compose and SwiftUI yields matching topology and
  coordinates (the only intentional difference is button height:
  48 dp on Android vs 44 pt on iOS, which is exactly what
  `lumo-parity`'s platform whitelist exists for).

  **Honesty rules (locked, identical on both platforms):**
    - Token references (`MaterialTheme.spacing.md`,
      `LocalDimensions.icon`, `Theme.dim.btn`, anything not a literal
      `N.dp` or bare pt) emit `ast-unresolved` with the token text as
      reason. Never a guess.
    - Unknown composables / views are `ast-unresolved` ("unknown
      composable: X" / "unknown view: X").
    - An unresolved container *taints* every descendant — coordinates
      relative to a guessed offset would not be honest. Sibling
      elements are NOT tainted by an unresolved sibling.

  **Exposed as:**
    - CLI: `lumo-render compose --file Screen.kt [...]`
    - CLI: `lumo-render swiftui --file LoginView.swift [...]`
      (both share `--target`, `--screen-width`, `--screen-height`,
      `--json`, `--out` flags)
    - Public API: `lumo.render.render_compose(...)`,
      `lumo.render.render_compose_file(...)`,
      `lumo.render.render_swiftui(...)`,
      `lumo.render.render_swiftui_file(...)`

- **`lumo-theory check --from <dir>`.** Reads every `*.json` from a
  directory (the natural shape of `lumo-render compose --out` /
  `lumo-render swiftui --out` per screen) and runs theory_check against
  each. `ast-unresolved` elements are skipped per the honesty rule —
  they have no coordinates to apply Fitts / Hick / reach checks to, and
  inferring would defeat the point. The aggregate exit code is 1 if any
  file had findings, 0 if all clean, 2 if the directory was empty or
  unreadable.

### Changed

- Roadmap reorganized: `lumo-render` becomes the next Phase 2 ship.
  `snapshot_input` (Roborazzi + swift-snapshot-testing capture libs)
  moves to Phase 3 as a *precision upgrade* — it earns its keep on the
  ~20% of screens where `lumo-render` falls back to `ast-unresolved`
  (runtime token resolution, dynamic type, weight siblings driven by
  state, lazy lists). The design doc at
  `docs/design/snapshot-input.md` is unchanged; the build order shifted.
- README: tool count bumped from seven to eight (`lumo-render` added).

### Notes

- Test suite: 180 → **231** (added 27 Compose tests + 24 SwiftUI tests,
  including a cross-platform parity sanity case). 100% pass, mypy
  strict clean.
- Both platforms ship in the same release deliberately. SwiftUI parity
  is non-negotiable for KMP teams — there's no scenario where a Compose
  screen exists without an iOS counterpart, and shipping Android-only
  rendering would have left the `lumo-parity diff --from` pipeline
  one-legged.

## [0.0.9] — 2026-05-18

A precision + ergonomics pass on `lumo-source` and `lumo-audit` after
dogfooding 0.0.8 against large mobile codebases. Findings dropped
from ~1.6k to ~287 on the largest app repo and from ~1.6k to ~11 on a
shared component library — the rest was either scratch
trees outside the codebase or the design system's own token declarations.
Wall time on the largest repo went from ~8s to ~2s.

### Fixed

- **Audit walker now skips editor / agent scratch trees.** `.claude/`,
  `.cursor/`, `.vscode/`, `.fleet/`, `.zed/` are added to `DEFAULT_SKIP_DIRS`
  alongside the existing `build/`, `node_modules/`, `Pods/` etc.
  Mobile monorepos commonly carry vendored AI tooling and worktree copies
  under `.claude/worktrees/` — these inflated one app repo scan from ~1.2k to
  ~16k files and produced thousands of duplicate findings. Out-of-the-box
  scans now hit only hand-written code.
- **`hardcoded_color` no longer flags the design system's own palette.**
  Two new honesty rules:
    - Filename hint: `*Colors*.kt`, `*Palette*.kt` (and `.swift` equivalents)
      are treated as the colour layer — every `Color(0xFF…)` / `Color(red:…)`
      literal there is intentional, not a finding. `Theme.kt` deliberately
      does NOT match (Theme files typically consume tokens; literals there
      remain a real finding).
    - AST hint: any literal whose enclosing call is `lightColorScheme(…)`,
      `darkColorScheme(…)`, `lightColors(…)`, `darkColors(…)`, `Colors(…)`,
      or `ColorScheme(…)` is also skipped — same logic, different surface.
  On a shared component library this dropped `hardcoded_color` from **1095 → 1**.
- **`undersized_tap_target` is now ancestor-aware.** Pre-0.0.9 a 24dp
  decorative `Icon` or 20pt `Image` was flagged identically to a 32dp
  `IconButton`. Now the check only fires when the element sits inside an
  interactive composable / view or a clickable modifier chain:
    - Compose: `Button`, `TextButton`, `OutlinedButton`, `ElevatedButton`,
      `FilledTonalButton`, `IconButton` (+ filled / outlined / tonal /
      toggle variants), `FloatingActionButton` (+ small / large /
      extended), `Switch`, `Checkbox`, `RadioButton`, `Chip` family, or
      a chain ending in `.clickable {…}` / `.combinedClickable` /
      `.toggleable` / `.selectable`.
    - SwiftUI: `Button`, `Link`, `NavigationLink`, `Toggle`, `Stepper`,
      `Picker`, `Menu`, `DatePicker`, `ColorPicker`, `TabView`, or a
      chain ending in `.onTapGesture {…}` / `.onLongPressGesture` /
      `.gesture(…)` / `.highPriorityGesture` / `.simultaneousGesture` /
      `.onHover` / `.buttonStyle(…)`.
  Decorative icons and badges are no longer noise; real undersized
  interactive elements still light up.
- **Findings carry a readable snippet.** The snippet field used to be
  the entire enclosing call expression — for chained Modifier / SwiftUI
  calls that meant the whole `Modifier.fillMaxWidth().background(…).
  padding(13.dp)` chain. Now the snippet is just the offending segment
  (`.padding(13.dp)`, `.frame(width: 20, height: 20)`, etc.), single
  line, capped at 120 chars.
- **Audit walker is ~4× faster on large monorepos.** Replaced
  `path.rglob("*")` + post-filter with `os.walk` + in-place
  `dirnames` pruning, so skipped trees are never descended into. The
  largest repo on a warm cache: 8.2s → 2.18s; a 1979-file repo: 2.75s.
  Smaller repos finish in well under a second.

### Notes

- This is a behaviour-only release: the public API surface is unchanged.
  The MCP tool registrations, CLI flags, JSON shape, and skill bundle
  are all the same as 0.0.8. Upgrading is safe; expect significantly
  quieter (and more accurate) findings.
- Test suite: 154 → **180** (added 26 tests covering the new whitelists,
  ancestor checks, and snippet shape). 100% pass, mypy strict clean.

## [0.0.8] — 2026-05-18

### Added

- **`lumo-figma`** — diff Figma design tokens against the audited code.
  Fetches COLOR + FLOAT variables from the Figma REST API
  (`/v1/files/{key}/variables/local`), resolves alias chains, picks a
  named mode (or each collection's default), and compares against a
  `lumo-audit --json` payload. Three buckets in the diff:
  - **matched** — token value present in Figma AND in code, with code
    occurrence count from the audit.
  - **unused_in_code** — token declared in Figma but no literal in code
    matches its value. Treated as **candidates for review**, not a
    hit-list for deletion — theme indirection
    (`MaterialTheme.colorScheme.*`, `LocalDimensions.*`,
    `Color("brandPrimary")`) is invisible to the AST audit, so a token
    may still be used via the design-system layer.
  - **missing_from_figma** — value used in code ≥ `--missing-threshold`
    times (default 3) with no Figma token. Strong candidate for
    promotion to the design system.
- **Match by value, not by name.** Figma names (`spacing/lg`) and code
  identifiers (`Dimens.lg.dp`, `Theme.spacing.large`) drift across
  projects. The only stable join key is the resolved hex / number.
  Names appear in the report for human reference, never as a match key.
- New MCP tool `lumo_figma_diff` — server now exposes **8 tools**.
- `lumo-figma diff` CLI accepts `--file-key` or `--url`, `--audit` JSON
  file or `--root` for inline scan, `--mode <name>`, `--missing-threshold`,
  `--json`, and `--out <file.md>`. Auth via `FIGMA_TOKEN` env var only —
  never via CLI flags (would leak into shell history).
- 22 new tests in `tests/test_figma.py` covering URL parsing (file/design/
  proto/board paths, node-id normalisation), payload parsing (COLOR +
  FLOAT, alias chains, alias cycles, mode selection, unknown types
  dropped), HTTP layer via `httpx.MockTransport` (header, 4xx error
  surfacing, env-var fallback, missing-env error), and diff math
  (value-only matching, threshold cutoff, hex normalisation, empty
  inputs). One new MCP wrapper-parity test. Suite: **154/154 pass,
  mypy strict clean**.
- CI gains a smoke check that asserts `lumo-figma` produces a clean
  `FIGMA_TOKEN`-missing error when invoked without auth.
- `httpx` added as an explicit dependency in `pyproject.toml`. It was
  already pulled in transitively via `mcp`; making it explicit avoids
  a surprise break if `mcp` ever drops it.
- `lumo-figma` script added to the installer's
  `listInstalledBinaries` (7 expected console scripts now).

### Out of scope (v1)

- **Figma styles** — the older token system (paint/text/effect
  styles). Requires a node-tree walk to extract values. Lands in a
  follow-up once variables coverage proves the diff model.
- **Frame-by-frame layout diff** — comparing screen geometry against
  Compose / SwiftUI screens is a different problem; lives behind the
  `snapshot_input` capture libraries in Phase 2.5.
- **Name-aware matching** — no `figma.mapping` config in
  `lumo.config.json` yet. Add only if real user cases show name-aware
  matching is materially better than value-only.

## [0.0.7] — 2026-05-18

### Added

- **`lumo-audit`** — whole-repository design-system audit. Walks every
  `.kt` / `.kts` / `.swift` file under `--root`, runs `lumo-source` on
  each, and aggregates two views:
  - **Drift hotspots.** Counts of findings by check, category,
    severity, and language. Tells you *what* to prioritise refactoring.
  - **Measured scale.** Frequency tables for every hardcoded padding /
    radius / size literal. Compares the top values against the
    configured scale to surface actual drift — strictly more useful
    than "this one file violates a rule." Token references
    (`MaterialTheme.spacing.md`, `Theme.spacing.md`,
    `Color("brandPrimary")`) are intentionally invisible so the table
    measures real literals, not theme usage.
- New MCP tool `lumo_audit_scan` exposes the same API. The MCP server
  now ships **7 tools total**.
- `lumo.config.json` gains an `audit:` section (`spacing_scale`,
  `radius_scale`, `exclude`, `top_n_values`). CLI flags override the
  config-file values.
- Hardcoded skip directories baked in: `.git`, `.gradle`, `build`,
  `Pods`, `DerivedData`, `node_modules`, `dist`, `out`, `__pycache__`,
  `.venv`, `venv`, `.idea`, `.pytest_cache`. Pass `--exclude <glob>`
  for additional project-specific filters.
- 17 new tests in `tests/test_audit.py` (positive + negative per check,
  scale-bucketing, top-N cap, language-only-when-present aggregation).
  Two new MCP wrapper tests. Suite: **131/131 pass, mypy strict clean**.
- CI e2e gains `lumo-audit scan --root examples` smoke check verifying
  the aggregate output mentions `undersized_tap_target: 2`, scale
  observations, and the `Off-scale values:` line.

### Notes

- `.lumoignore` support is **deliberately deferred** — see the Backlog
  section of `ROADMAP.md`. The hardcoded skip list plus CLI `--exclude`
  globs cover the common case; we want real-user feedback before
  introducing a new file format.
- HTML report rendering is also deferred (markdown + JSON outputs are
  enough for CI, and adding a templating dep would re-introduce supply-
  chain surface that Socket would flag). Logged in ROADMAP as `audit_html`.

## [0.0.6] — 2026-05-17 (both PyPI + npm — version-sync release)

### Changed

- **Versions now sync across PyPI and npm.** `lumo-mobile` (PyPI) and
  `@onexeor/lumo` (npm) drifted apart during the early supply-chain
  fixes: PyPI sat at 0.0.4 while npm reached 0.0.5. From now on **both
  packages bump together to the same number** — even when only one side
  changed code. Easier to reason about, easier to support. This release
  pulls PyPI all the way to 0.0.6 to catch up with npm in one move,
  rather than leaving them one apart again.
- **Fresh skill bundle in the npm tarball.** `installer/skill/` is
  regenerated by `installer/scripts/bundle-skill.js` and now ships
  `lumo-source` for both Compose and SwiftUI. The 0.0.5 npm tarball
  still carried a SKILL.md from v0.0.1 — every `npx @onexeor/lumo init`
  was installing an outdated skill without the source-AST tool. Missing
  the bundle-skill step at release time was the root cause.
- **CI e2e now exercises `lumo-source`** end-to-end against two anchor
  files: `examples/source_bad_compose.kt` and
  `examples/source_bad_swiftui.swift`. Each has one finding per check
  category plus counter-cases (`MaterialTheme.*`, `Color.red`,
  `Color("brandPrimary")`) that must NOT trigger. Five console scripts
  must exist after install, not four.
- README — `the three CLIs` → `the Lumo CLIs`; `four shipped tools` →
  rephrased to drop the count and mention `tree-sitter` AST walking.

### Notes

- PyPI 0.0.6 is a **version-sync release** — the Python code is
  identical to 0.0.4. No new behaviour, no new tools, no new
  dependencies. Only `version` strings change. (PyPI 0.0.5 was never
  published; we jumped 0.0.4 → 0.0.6 deliberately to land both
  registries on the same number in one move.)
- npm 0.0.6 ships the SKILL bundle update; without it `npx init` would
  continue installing a SKILL.md that doesn't mention `lumo-source`.

## [0.0.4] — 2026-05-17

### Added

- **SwiftUI support in `lumo-source`.** The same four checks
  (`undersized_tap_target`, `off_scale_spacing`, `hardcoded_color`,
  `off_scale_radius`) now apply to `.swift` files via `tree-sitter-swift`.
  - Apple HIG minimum tap target = **44pt** (not the Compose 48dp).
  - SwiftUI uses bare `pt` numbers — `.padding(16)` not `.padding(16.dp)`.
  - Colour check recognises `Color(red:green:blue:)`,
    `Color(.sRGB, red:..., green:..., blue:...)`, and skips named
    constants (`Color.red`), asset-catalog lookups (`Color("brand")`),
    and `Color(hex: "…")` custom extensions per the honesty rule.
  - Same spacing/radius scales as Compose — dp and pt are physically
    equal on screen, so the budget transfers unchanged.
- **`lumo-source` language auto-detect**: language inferred from the
  file extension (`.kt`, `.kts`, `.swift`). Required `--lang kotlin|swift`
  when reading from stdin.
- New MCP tool `lumo_source_check_swiftui` wrapping the same API. The
  MCP server now exposes 6 tools total.
- 23 new tests in `tests/test_source_swiftui.py` covering positive +
  negative cases per check, plus 2 new wrapper-parity tests in
  `tests/test_mcp.py`. Suite: 114/114 pass, mypy strict clean.

## [0.0.3] — 2026-05-17

### Added

- **`lumo-source`** — AST-based design-system drift checks for Jetpack
  Compose. Parses `.kt` files with `tree-sitter-kotlin` and flags four
  patterns the layout-based checks can't see without runtime data:
  - `undersized_tap_target` (a11y, high) — `Modifier.size(N.dp)` with `N<48`
  - `off_scale_spacing` (consistency, medium) — padding off the scale
  - `hardcoded_color` (token, medium) — raw `Color(0xFF…)` constants
  - `off_scale_radius` (consistency, low) — `RoundedCornerShape` off scale
  - Token references (`MaterialTheme.*`, `LocalDimensions.*`) are
    intentionally **not** flagged — we cannot resolve runtime values
    statically, so the honest answer is to skip rather than guess.
- New MCP tool `lumo_source_check_compose` wrapping the same API.
- `lumo-source` exposed as a console script (`pip install lumo-mobile`
  now installs the binary alongside `lumo-wcag` / `lumo-theory` /
  `lumo-parity` / `lumo-mcp`).
- 20 unit tests in `tests/test_source.py` covering positive + negative
  cases for every check, plus aggregation and custom-scale paths.

## [0.0.5] — 2026-05-17 (installer only)

### Changed

- Removed inline markdown URL links from `installer/README.md`. Socket
  flags string-encoded URLs in package content as a supply-chain risk
  signal even when the URL is in documentation. The remaining URL is
  in `package.json#repository.url`, which is a required npm field used
  by the npm.js page to show the Repository link — we keep it
  deliberately.
- No behaviour change: the installer CLI works exactly as in 0.0.4.

## [0.0.4] — 2026-05-17 (installer only)

### Changed

- **Zero npm dependencies.** Removed `commander`, `kleur`, and `prompts`
  from the installer in favour of Node built-ins and tiny in-tree helpers
  (`src/lib/style.js`, `src/lib/prompt.js`). Two reasons:
  1. Socket.dev dependency alerts on @onexeor/lumo 0.0.3 came from these
     three packages — `URL strings` and `Environment variable access`
     supply-chain signals plus an `Unmaintained` flag on `sisteransi`
     (a transitive dep of `prompts`, last released 2020). With zero
     deps the dependency-tree surface area Socket scans is now empty.
  2. The total replacement cost is small — argument parsing moved to
     `node:util` `parseArgs` (Node ≥18.3), styling is six ANSI helpers,
     and the prompt is a 60-line numbered-list select that falls back
     to the first option on non-TTY stdin.
- `engines.node` bumped from `>=18` to `>=18.3` for `parseArgs`.

### Notes

- No user-facing CLI surface change. `lumo init`, `lumo doctor`,
  `lumo uninstall` all accept the same flags and behave the same way.
- Smoke-tested end-to-end on a fresh machine: `npm install` shows
  `└── (empty)`, `lumo init --ai claude --dev --no-mcp` runs through,
  `lumo doctor` reports green.

## [0.0.3] — 2026-05-17 (installer only)

### Changed

- **Supply-chain hygiene.** Removed the `prepack` lifecycle script from
  `installer/package.json`. Socket.dev (and other npm supply-chain
  scanners) flag any package that defines lifecycle hooks — even ones
  that only run on the maintainer's machine — because in principle an
  attacker could put malicious code there. Our `prepack` only copied
  `/skill` into `installer/skill` before packing, which is now done
  explicitly by `installer/scripts/release.sh` instead. No user-facing
  behaviour change: `npm install @onexeor/lumo` was never running that
  script anyway.
- Renamed the npm script from `prepack` to `bundle-skill`. Maintainers
  publishing a new version run `bash installer/scripts/release.sh`
  which bundles the skill, packs, and publishes in one shot. Also
  supports `--dry-run`.

## [0.0.2] — 2026-05-16 (installer only)

### Fixed

- `npx @onexeor/lumo init` now installs the correct PyPI package
  (`lumo-mobile`). The 0.0.1 npm tarball was published before the
  package rename and still referenced `lumo-tools`, which is not on
  PyPI — every fresh install failed with "Could not find a version
  that satisfies the requirement lumo-tools".

This is an installer-only release. The Python tools (`lumo-mobile` on
PyPI) and the Claude Code skill bundle are unchanged.

## [0.0.1] — 2026-05-16

First public release. Four working tools, five install paths, MCP support
out of the box.

### Added

- `lumo-wcag` — W3C luminance + contrast checker with OKLCH auto-correct
  that preserves chroma and hue while pushing pairs above WCAG AA / AAA.
- `lumo-theory` — cognitive-science layout checks: undersized tap
  targets, relative Fitts difficulty for primary actions, Hick overload
  in equal-weight choice groups, Gestalt proximity violations, one-handed
  reachability.
- `lumo-parity` — cross-platform diff between Android (dp) and iOS (pt)
  layouts. Component presence, sizing diff, design-system token validation,
  whitelisted platform divergences (Material 48dp vs Apple HIG 44pt, etc.).
- `lumo-mcp` — Model Context Protocol server exposing all of the above
  to Claude Code, Cursor, Continue, Aider, Goose, Zed, OpenAI Codex CLI.
- Claude Code skill (`skill/SKILL.md`) with explicit triggers, anti-triggers,
  decision tree, output contract, and worked examples per tool.
- `@onexeor/lumo` npm installer with `init / doctor / uninstall` and four
  supported AI clients (Claude, Cursor, Codex, generic).
- `lumo-mobile` published to PyPI for `pipx install lumo-mobile`.
- `skills.json` for `npx skills add OneXeor-Dev/lumo`.
- `.claude-plugin/marketplace.json` for the Claude Code plugin marketplace.
- 67 tests covering WCAG anchors (WebAIM / Material / Apple), theory
  layout cases, parity findings, and MCP wrapper parity with the
  underlying Python API.
- Example layouts (`examples/parity_*.json`, `theory_*_layout.json`,
  `lumo.config.json`) used in the SKILL.md worked examples and in CI.

### Notes

- Python tools are deterministic. None of the four shipped tools depends
  on an LLM at runtime.
- The cognitive-science checks deliberately do **not** report absolute
  Fitts MT or Hick RT in milliseconds — those depend on device-specific
  constants with ±40% variance across studies. Lumo returns relative
  ratios and discrete flags only.
- Nielsen heuristics are present in the SKILL.md as inline manual-review
  guidance but intentionally **not** in the `theory_check` tool — they
  aren't reliably numeric.

[0.0.1]: https://github.com/OneXeor-Dev/lumo/releases/tag/v0.0.1
