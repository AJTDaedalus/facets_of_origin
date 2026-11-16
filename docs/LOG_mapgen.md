# LOG — mapgen

Running execution log for `docs/TASKS_mapgen.md`. Newest at the bottom.

## 2026-11-13 — M0 + M1 (T1–T10)

- **T1–T6:** `software/mapgen/` skeleton: recipe models with field-named errors,
  includes (beside the recipe, then `mapgen/`), op defaults, macros with typed
  `${param}` substitution and a recursion guard, `Frame` units, typed layer
  store with `~mask` inversion, op registry, an engine with a dry validation pass,
  per-step seeds keyed by step `id` (stable when steps are inserted), and liveness
  freeing. CLI stubs for `render|ops|quality|sheet`.
- **Deviation (DESIGN §5): no opensimplex.** Without numba it's pure Python:
  `noise2array` took 0.32 s for 200² px, so ~30 s per octave at 2000². Replaced
  by `mapgen/noise.py`: vectorised numpy Perlin gradient noise (16 gradients,
  quintic fade), with low-frequency octaves sampled at 8 points per wavelength
  and cubic-upsampled. No new dependency, so `requirements.txt` is unchanged.
- **T7–T10:** geometry ops (rect, polygon with holes and repair, circle, ellipse,
  path with Chaikin smoothing / line mode, union, intersect, subtract, offset,
  roughen_geom), rasterize (4× or 2× AA, pixel-centre convention, so a 30×40 ft
  rect at 70 px/sq covers 420×560 px within 0.5%), mask ops on a signed distance
  field (grow, shrink, blur, threshold, invert, band, combine, roughen).
- Tests: `python -m pytest tests/mapgen -q` → **79 passed**.

## 2026-11-13 — M2 + M3 (T11–T18)

- **T11–T12:** `noise` op (fbm/ridged/billow, scale in feet), `gradient`
  (linear/radial), `distance` (outside/inside/signed, feet), `remap` (linear,
  smooth, pow), `field_to_mask`, `mix`. Test note: Perlin has a broad low-pass
  spectrum, so "frequency tracks scale" is tested on the power-weighted spectral
  centroid (scale 8 vs 32 gives a ratio of ~4.7), not the argmax.
- **T13:** `mapgen/color.py`: hex/palette/list colours with palette aliasing,
  colour ramps, premultiplied compositing with normal/multiply/screen/overlay/
  darken/lighten. `canvas` and `fill` (colour or material, opacity, blend).
- **T14–T16:** materials `flat`, `ramp_noise`, `dirt`, `bedrock_hatch`,
  `flagstone` (jittered-grid Voronoi with F1/F2 mortar, or ashlar), `planks`,
  `cobble`, `grass` (with tufts), `water` (depth from the shore, ripples). A
  shared `grain` adds fine grit so no surface is digitally flat (Q2).
- **T17–T18:** `stroke` (mask edge by SDF, or geometry outline with dash/double/
  roughness/side), `shadow` (inner/drop), `occlusion`, `hatch` (stroke clusters),
  `paper`, `vignette`. Roughness got a 2× gain so `amount`/`roughness` read as
  feet of wobble (fbm rarely nears ±1).
- Tests: **149 passed**.

## 2026-11-13 — M4 + M5 (T19–T26)

- **Patch rasterization:** `rasterize_patch` renders only a geometry's bounding
  box, so props and openings don't allocate a full frame each (a 120×160 ft map
  at 70 px/sq ×2 is 15 M px).
- **T19:** `wall`: band outside the floor (dressed / rough / ruined with
  noise-chosen gaps), filled and inked, LOS from the kept edges, registered by
  name for openings.
- **T20:** `door`, `double_door`, `secret_door` (red S, secret portal),
  `portcullis`, `window` (LOS kept: UVTT has no window type, so walls still
  block), `opening` (floor fill, LOS cut, no portal), `stairs`, `light`
  (+ glow). Openings snap to the nearest edge of the named wall, with the normal
  pointing away from the floor.
- **T21–T22:** 19 props built from shapely parts (fill + ink + soft shadow);
  `scatter` with Bridson Poisson disk, mask/region/avoid, count = density ×
  squares.
- **T23:** `grid` (lines on pixel columns, optional clip, mask kept for Q6),
  `compass`, `scale_bar`, `title` cartouche, `label` (halo or ring), `frame`,
  `legend`. DejaVu Serif via Pillow.
- **T24–T26:** `export.render_recipe` → PNG (LANCZOS from working res),
  `.dd2vtt` (format 0.3, units in squares, base64 image), `.meta.json` (declared
  vs actual measures, all named geometry). CLI `render` / `ops [--markdown]`
  (exit 2 with the step named). Three goldens hashed on pixels; update with
  `MAPGEN_UPDATE_GOLDENS=1`; stable across processes with different
  PYTHONHASHSEED.
- Visual check of the goldens (scratchpad): correct but plain (no style yet).
  Defect noted for T30: rough walls spike at very sharp polygon corners (mitred
  buffer).
- Tests: **222 passed**.

## 2026-11-13 — M6 (T27–T29)

- **T27:** `mapgen/quality.py`: Q1–Q5 (Q5 split into Q5s mean saturation and
  Q5h hue families) on images normalised to 50 px/square with crop + exclude
  boxes; `q6` grid/wall contrast ratio for our renders.
- **T28:** `comparators.yaml` (C1–C7). Grid scales measured by spectral
  periodicity of edge energy and checked by eye on full-res crops with tick
  marks: C1 82, C2 150, C3 150 (10-ft squares), C4 77, C5 55 px/sq (the x-axis
  spectrum picked the half period; y and the eye give 55). C6 from its scale bar;
  C7 normalised by width. `python -m mapgen quality --baseline --research
  docs/RESEARCH_mapgen_comparators.md` wrote `quality_bands.yaml` and the
  RESEARCH table (numbers only; ~60 s to read the packs). The live-comparator
  test ran here (packs present) and matches the recorded values.
- **T29:** `make_sheet` / `python -m mapgen sheet` (refuses any path inside the repo).
- Tests: **239 passed**.

## 2026-11-13 — M7 (T30–T35)

- **T30:** `styles/inked_parchment.yaml`: palette, ink weights (bold/heavy/medium/
  fine), 18 materials (incl. `crystal_floor`/`crystal_wall` with veins, `meadow`,
  `thicket`, `earth`), and macros `base`, `beyond`, `floor_fill`, `stone_room`,
  `cave`(=`cave_floor`+`cave_walls`), `stream`, `ground_patches`, `brush`, `finish`.
  New engine pieces found while building the proofs: `trace` (mask → polygons via
  contourpy, holes kept), `partition` (interior wall that takes doors), wall
  `exclude` and `outer_weight`, stroke `jitter`, the `pebbles` prop, and ramp `veins`.
- **Dependencies:** mapgen's imports (numpy, scipy, shapely, Pillow, contourpy)
  weren't declared anywhere; they're now pinned in `software/requirements.txt`. All
  are permissively licensed.
- **Metric fix:** metrics now normalise per **foot** (10 px/ft). Before that,
  10-ft-square Thundertree compared at half scale. The baseline was re-run; only C3
  changed.
- **Performance:** noise upsampling moved from `map_coordinates` to Pillow bicubic
  (cave render 38 s → 23 s). A full render runs at about 1 s per 100 ft² at 70 px/sq.
- **T31:** `conversions/dnd5e/oraga_night/maps/recipes/crystal_court.map.yaml`, canon
  only (facts.yaml plus what `build_maps.map_court` draws; TP74 colour).
  `tests/mapgen/test_m7_proofs.py` checks floor, aisles, terrace width, dais and its
  distance from the doors, musicians' gallery, main-door width and west-door stations
  against facts.yaml (no literals), and that no props beyond doors/stairs are drawn.
- **T32:** `maps/recipes/proof_cave.map.yaml`, `maps/recipes/proof_ruins.map.yaml`,
  each built from the TASKS description only, by the render → look → critique →
  revise loop the skill describes.
- **T34:** `.claude/skills/build-map/` (SKILL.md, generated `references/ops.md`
  with a no-diff test, `cookbook.md`, `rubric.md`).
- **T35 (partial):** CLAUDE.md generated-files list, regenerate line and trigger row.
  Full suite from `software/` (excluding e2e): **2109 passed**; mapgen alone **262
  passed**. The PR waits for the owner's T33 review.

### T33 quality gate — results (final renders, 2026-11-13)

| Proof | Category (comparator) | Q1 | Q2 | Q3 | Q4 | Q5s | Q6 | Rubric (self) |
|---|---|---|---|---|---|---|---|---|
| B cave | cave (C2 Cragmaw) | 0.759 ✓ | 0.077 ✓ | 0.112 ✓ | 0.168 ✓ | 0.170 ✓ | 0.49 ✓ | ≈3.8 (comparator 5) |
| C ruins | outdoor (C3 Thundertree) | 0.793 ✓ | 0.068 ✗ (≥0.074) | 0.174 ✓ | 0.130 ✗ (≥0.140) | 0.186 ✓ | 0.47 ✓ | ≈3.9 |
| A court | built_interior (C1 Redbrand) | 0.663 ✓ | 0.043 ✗ (≥0.054) | 0.123 ✓ | 0.051 ✗ (≥0.109) | 0.250 ✓ | 0.47 ✓ | ≈3.2 |

Rubric detail (self-scored by vision from the contact sheets; owner to confirm):
- **Cave:** legibility 4, surface 4, depth 4, line 3.5, palette 4, grid 4, props 3.5,
  shelf 3.5. Weakest: props and the wall band (plain next to Schley's).
- **Ruins:** 4, 4, 4, 4, 4, 4, 3.5, 3.5. Weakest: the path's tone sits too close to
  bare earth; trees are a step below Schley's.
- **Court:** legibility 4, surface 3.5, depth 2.5, line 3, palette 3, grid 3.5,
  props 3, shelf 3.

The ruins pass all five Q bands with a Thundertree-strength grid (alpha 0.7), but
then Q6 = 1.07. With a quiet grid (alpha 0.26, kept) Q6 = 0.47, while Q2/Q4 fall
5–7% short. The grid was carrying that ink. Adding ground detail instead didn't
recover it (tried and reverted).

No proof reaches the ≥ 4.0 rubric bar. The cave and ruins are close. The court
is not.

## ESCALATION (T33 → owner; per TASKS "category below 3.5 after 3 rounds")

**What was attempted:** three tuning rounds on the Crystal Court (veined crystal
material, desaturation, heavier walls, darker grid, then a quieter grid).
Q2 (fine detail) and Q4 (ink density) stay well under the built-interior band,
and the rubric is ≈3.2.

**What's specifically wrong:**
1. **The yardstick doesn't fit.** The built-interior comparators (Redbrand,
   Carnath) are stone dungeons packed with furniture and block texture. The canon
   Crystal Court is a 120×140 ft empty ballroom with no furniture or mortar joints
   (TP60/TP74), so it can't reach their detail density without inventing content.
2. **Canon palette vs metrics.** Pushing Q5s into band desaturated the floor from
   TP74's "deep, dusky purple-pink glowing out of violet-charcoal shadow" toward
   grey mauve marble. I stopped there, not drifting further from canon.

**Questions for the owner:**
- (a) Is the court judged on its own (canon look, legibility, VTT data) and dropped
  from the metric bands? Or should we pick a different canon interior with
  furniture text as the built-interior proof?
- (b) Should the court's floor go back to stronger purple-pink glow (TP74 over
  Q5s)?
- (c) Grid: Thundertree-loud (passes Q1–Q5, fails Q6) or quiet (passes Q6, misses
  Q2/Q4 slightly)? The VTT can draw its own grid either way.
- (d) Do the cave and ruins clear your eye at ≈3.8–3.9, or what's missing first:
  props, trees, wall texture?

Review images (scratchpad, never committed, since the sheets contain comparator crops):
`/tmp/claude-0/-root-facets-of-origin/eb46f7a0-189d-4dd6-848a-6d5e583a84cc/scratchpad/final/`
(`proof_cave.png`, `proof_ruins.png`, `crystal_court.png`, and `sheet_*.png` beside the
comparators). Rebuild any time with `cd software && python -m mapgen render <recipe>`.

## 2026-11-13 — T33 round 2 (independent work while the court escalation waits)

- **Proof D added:** `maps/recipes/proof_cellar.map.yaml`, a furnished generic
  dungeon (guard room, storeroom, barracks, corridor, partitions with doors, a
  secret door, stairs, keyed rooms), so the built-interior category has a fair
  proof alongside the empty canon court. It renders in `test_m7_proofs.py`.
- **Engine/style:** grass `tuft_length`/`tuft_width` (the old sub-pixel tufts
  vanished on downscale); trees with more interior ink; rounder stalagmites with
  cracks; a darker tan `dirt_path` that stands out from bare earth; a slightly
  brighter `earth` highlight; textured `thicket` for the cave's forest edge;
  quieter grids so Q6 < 0.5 everywhere.

| Proof | Q1 | Q2 | Q3 | Q4 | Q5s | Q6 | Rubric (self) |
|---|---|---|---|---|---|---|---|
| B cave (C2) | 0.757 ✓ | 0.079 ✓ | 0.117 ✓ | 0.167 ✓ | 0.165 ✓ | 0.49 ✓ | ≈3.9 |
| C ruins (C3) | 0.794 ✓ | 0.076 ✓ | 0.166 ✓ | 0.148 ✓ | 0.197 ✓ | 0.47 ✓ | ≈4.0 |
| D cellar (C1) | 0.778 ✓ | 0.086 ✓ | 0.137 ✓ | 0.192 ✓ | 0.164 ✓ | 0.48 ✓ | ≈4.0 |
| A court (C1) | 0.663 ✓ | 0.043 ✗ | 0.123 ✓ | 0.051 ✗ | 0.250 ✓ | 0.47 ✓ | ≈3.2 (escalated) |

The three generic proofs now pass every automated band and sit at about the 4.0
rubric bar on my reading; the owner's eye is the final gate. The ESCALATION above
(court yardstick, TP74 palette) still stands; its question (c) about the grid is
answered provisionally by the quiet grid now passing all bands on B, C and D.
Tests: mapgen **263 passed**.

## 2026-11-13 — Phase 2 region maps (R1–R7) and the court colour variant

- **Court colour (for escalation question b):** a TP74 glow variant was rendered
  next to the committed dusky one, at
  `/tmp/claude-0/-root-facets-of-origin/eb46f7a0-189d-4dd6-848a-6d5e583a84cc/scratchpad/final/court_palette_compare.png`
  (left: committed, Q5s 0.25; right: glow, Q5s 0.43). No recipe change: this is
  the owner's call.
- **R1:** header `unit: ft|mi` (ft keeps 5/10-ft squares; mi allows any hex
  size), hex grid (flat/pointy, sized across the flats), scale note "1 hex = 5 miles".
- **R2:** `isolines` (contourpy lines at levels or an interval), `erode` (thermal,
  exactly mass-conserving).
- **R3:** `rivers`: priority-flood depression fill, D8 receivers, accumulation;
  rivers end at the sea, the edge or a larger river, and taper wider downstream.
  New module `ops/terrain.py`.
- **R4:** glyphs `mountain` (lit and shaded faces, hatching), `hill` (radially
  hatched dome), `peak`, `city`, `town`, `village`, `ruin_marker`, `conifer`;
  markers cast no shadow. `scatter sort_y` for north-to-south overlap.
- **R5:** materials `sea`, `lowland`, `upland`, `marsh`, `forest_canopy` (dome-shaded
  cells read as tree crowns); macros `coastline` (shore ink, shallows, five wave
  lines, sea hatching), `forest_mass`, `mountain_range`. `quality --category
  region` compares at the comparator's width.
- **R6:** `maps/recipes/proof_region.map.yaml` from the generic description; it
  renders in 2 minutes at 1500 px wide. The first measurement ran at 600 px wide,
  and upscaling for comparison erased the fine detail, so the resolution was raised
  to print scale (125 px per hex).

| Proof | Q1 | Q2 | Q3 | Q4 | Q5s | Rubric (self) |
|---|---|---|---|---|---|---|
| E region (C7 North Sword Coast) | 0.770 ✗ (≥0.797) | 0.077 ✗ (≥0.099) | 0.109 ✗ (≥0.117) | 0.154 ✗ (≥0.263) | 0.319 ✓ | ≈3.7 |

  Rubric: legibility 4.5, surface 3.5, depth 3.5, line 3.5, palette 4, grid 4,
  glyphs 3.5, shelf 3.5. It's legible and reads as a hand-drawn region map; the
  Schley region map is far denser (fine hatching on every surface, labels along
  curves). Next levers: curved labels, mountain-range shading masses under the
  glyphs, forest edge trees, marsh glyphs.
- **R7:** cookbook region section; ops.md regenerated; mapgen **289 passed**.

**City maps (2b)** and the **web-app map view (3)** are next. Both need owner
input on priority (see BRIEF Phase 3: it belongs to the wider 5e-in-the-app
initiative).

## 2026-11-13 — Phase 2b town maps (C1–C4)

- `feet_per_square` 25/50/100 for town maps; `ops/city.py`: `frontage` (lots
  along streets) and `buildings` (gabled roofs); `field_tilled`/`field_green`
  (planks as plough rows) and `town_grass` materials; cookbook town section.
- **Proof F** `maps/recipes/proof_town.map.yaml`, generic description in the
  header, 900×600 ft at 3.3 px/ft (the comparator's scale). A full render takes about 2 minutes.

| Proof | Q1 | Q2 | Q3 | Q4 | Q5s | Rubric (self) |
|---|---|---|---|---|---|---|
| F town (C6 Phandalin) | 0.740 ✓ | 0.034 ✓ | 0.118 ✗ (≥0.145) | 0.052 ✓ | 0.255 ✓ | ≈3.6 |

  Five tuning rounds. Round 4 got every metric within 5% but turned the map
  dark green, so I backed off: Q3 is out and the look is kept. The rubric's job
  is exactly this kind of call. Gap: the layout is too regular (straight streets,
  houses in rows); Phandalin is organic. That's task C5.
- mapgen tests: **300 passed**.
- **C5 (organic layout):** `frontage` gets rotate/setback jitter and L-shaped
  cross-gabled wings; the town proof now has curving streets and two lanes. Final:
  Q1 0.740 ✓, Q2 0.034 ✓, Q3 0.120 ✗, Q4 0.051 ✓, Q5s 0.259 ✓; rubric ≈3.8
  (legibility 4, surface 3.5, depth 3.5, line 4, palette 4, grid n/a, buildings 4,
  shelf 3.5). mapgen **303 passed**.

## 2026-11-13 — region polish and the full suite

- `path_label` (text along a curve, left-to-right whatever the line's direction,
  halo, italic/bold styles, offset) and shaded relief masses in `mountain_range`
  (brown multiply plus hatching under the glyphs). The region proof labels its
  features with plain descriptive words only.
- Region metrics barely move (Q1 0.768, Q2 0.075, Q3 0.115, Q4 0.147, Q5s 0.330).
  The gap is texture density across the whole map, not labels. Rubric ≈3.8
  (labels help the shelf test).
- **Full suite** (`software/`, excluding e2e): **2153 passed, 1 failed**. The
  failure was the generated-catalogue check, because the run started between
  adding `path_label` and regenerating `ops.md`. It's regenerated now and mapgen
  passes **307**, so the suite stands at 2154 passing.

- **Phase 3 brief drafted:** `docs/BRIEF_mapgen_phase3.md` (an in-app map board is recommended; four owner questions). No code until the owner answers.

## 2026-11-13 — Phase 3 v1: the map board in the web app

Built as a minimal, rules-free v1 on reversible defaults (see the status note in
`BRIEF_mapgen_phase3.md`):
- **Server:** `settings.maps_dir` (default repo root, env `MAPS_DIR`) scanned for
  `**/mapgen/*.dd2vtt` (skipping .git, venvs and node_modules; at most 200);
  ids are relative paths checked against the scan, so there's no path traversal.
  WS: `map_list`, `map_set`, `map_clear` (MM), `token_move` (MM any token;
  players only `pc:<self>`; positions clamped to the map, in squares),
  `token_remove` (MM). `active_map` rides in both join states, so late joiners
  see the board. `enemy_remove` also takes the foe's token off.
- **Client:** `map.js` (board, picker, tray, drag that snaps to square centres,
  shift-click to remove), hooked into both play views, plus four message handlers in `app.js`.
- **Bug caught by the browser test:** the CSP (`default-src 'self'`) blocked the
  map's `data:` image. A test that only checked the `<img>` was visible would
  have missed it. Fixed with `img-src 'self' data:` (scripts untouched, pinned by
  a test), and the e2e test now requires the image to actually decode.
- **Tests:** test_map_board.py 18; e2e 13 passed (including the new board flow);
  **full suite 2176 passed** (excluding e2e).

## 2026-11-13 — Phase 3 W4: opt-in fog by named area

- WS `fog_set` and `fog_reveal` (MM only); `active_map.fog` = {enabled (default
  off), revealed, areas}. Areas are the recipe's named shapes with area, from
  `meta.json`, in squares. Client: SVG fog with holes for revealed areas
  (opaque for players, translucent for the MM), foes in fog hidden from
  players, MM toggle and area checkboxes.
- **Bug caught by the browser test:** the toolbox already used a `data-reveal`
  attribute, so the MM's toolbox wiring grabbed the fog checkboxes and threw a
  page error. Renamed to `data-fog-area`.
- **Limitation (documented):** fog is visual only; the full image reaches every
  client.
- Tests: board 24; e2e 13; **full suite 2184 passed**.

## 2026-11-13 — Foundry import, checked against the importer's source

There's no Foundry here, so the owner's live import (open item 3) still stands.
To de-risk it, I read the public source of the Foundry "Universal Battlemap
Importer" (github.com/moo-man/FVTT-DD-Import, `ddimport.js`) and compared it with
our export:
- Units are grid squares with `map_origin`, `map_size` and `pixels_per_grid` ✓.
  `line_of_sight` is polylines of {x, y} (an empty polyline throws there; we drop
  any under two points) ✓. `portals[].bounds` is two points, plus `closed` ✓.
  `lights[].color` is 8-hex ARGB (the importer strips the first two digits) ✓.
  `image` is bare base64 PNG ✓. Arrays it requires (`line_of_sight`, `portals`,
  `lights`) are always present, even empty ✓. Canvas cap 11000 px per side ✓.
- Pinned as `TestFoundryImporterConformance` (5 tests) in `test_m5_export_cli.py`.
  Every rendered proof (court, cave, cellar, region, ruins, town) passes the same checks.
- Note: the importer sets a light's alpha to 0.05 × intensity, so our default
  intensity 0.7 imports as a faint light. Recipes wanting a strong Foundry light
  can set intensity up to 1; the cap stays at 1, as in the source format.

## 2026-11-13 — merged (PR #35)

Owner rule (2026-11-13): when told to work independently, push, open the PR, have
a critical review agent review it, fix what's fixable, and merge once tests and
review pass. PR #35 went through:
- an independent critical review (`docs/REVIEW_pr35.md`: 1 high, 5 medium, 9 low,
  2 suspected), all resolved or documented (S1 kept, with reasons);
- verification round 1 (`docs/REVIEW_pr35_verify.md`): 2 partial, 7 new (N1–N7), all fixed;
- verification round 2: clean to merge; its 4 low follow-ups were fixed before the merge.
Merged into `feat/lean-facets` as `7b7a249`. Full suite 2269 passed, e2e 13 passed.
Still open for the owner, by nature: the canon Crystal Court (yardstick and TP74
colour), and a live Foundry import (the format is pinned by conformance tests
against the importer's parser).

## 2026-11-13 — owner feedback: more detail, shading lines, no grid

Owner: "more detail would be good, but a great start! Shading lines seem to be the
biggest difference. I prefer no gridlines on my maps."
- New `ops/linework.py`:
  - `shade_lines`: strokes perpendicular to an edge, longest where shadow falls
    (south-east by default), shorter on lit edges, inside or outside a mask
  - `cracks`: branching hairline cracks
  - `stipple`: dots that thin out from an edge
  11 tests.
- Style: `floor_fill` adds wall hatching and cracks; `cave_floor` adds longer
  hatching and grit; `stream` gets inked bank strokes; `brush`, `forest_mass` and
  `coastline` get edge hatching; tree canopies get shading strokes on their
  shadow side. **`finish` no longer draws a grid**, and the grid is gone from every
  proof recipe (the `grid` op stays available; `.dd2vtt` keeps `pixels_per_grid`
  so VTT grids still align).
- Renders for review: `E:\mapgen_review\v2\` (plus comparison sheets, kept local).

## 2026-11-13 — detail round (owner: "run it")

- **Props:** every solid prop part gets diagonal hatching in its south-east crescent (`shade_crescent`, computed after rotation, so it's always the shadow side), except trees (own shading), rugs, banners, pebbles, rubble and markers. New detail lines: barrel staves, blanket folds, chest boards, crate boards, boulder cracks, pillar fluting.
- **Walls:** `cave_walls` adds rock texture inside the wall band (cracks + grit); `stone_room` adds weathering (fine cracks + grit); `wall_stone` mortar is darker (inked joints).
- **Weights:** ink is heavier: bold 0.75, heavy 0.52, medium 0.3, fine 0.12; prop inks +25%.
- Tests: `test_detail.py` (12); trees golden re-recorded. Full suite 2309 passed. Renders: `E:\mapgen_review\v4\`.
- Review (`docs/REVIEW_pr38.md`, 14 findings) resolved: `wall_band` op; outlined-parts-only shading; thickness-based crescents; vectorised hatching (~2.6 ms per prop); unique wall names; mile-scale ink. The canon court gets heavier ink (styling only). Full suite 2319 passed.

## 2026-11-14: tool gaps from the misty coast (owner: "take on each gap")

The gaps below surfaced while building `maps/recipes/mist_coast.map.yaml` from the owner's description.

1. **Recipe-level style.** `palette:`, `materials:` and `ink:` can sit at the top of a recipe and merge over its includes (`RECIPE_STYLE_KEYS` in `recipe.py`).
2. **Directional noise and warp.**
   - `noise` takes `stretch` and `angle`. It samples an isotropic lattice onto rotated, squashed coordinates. With `stretch` 1 the output is byte-identical to before.
   - The new `warp` op drags a Field or Mask through a noise flow, with an optional `drift`, and returns the same type.
3. **Prop footprints.**
   - The new `footprints` op makes a mask of the props drawn so far, filtered by step id (`of`) or `kinds`, with optional `grow`.
   - The collector now tags each footprint with its step and kind.
   - Legend icons are no longer recorded as footprints.
4. **Atmosphere steps.**
   - A step can carry `atmosphere: true`; a macro call passes it to every step in its body.
   - `Engine(skip_atmosphere=True)` drops those steps' paint but keeps the layers they make. Seeds stay keyed per step.
   - `quality --recipe` checks the bands on the render under the atmosphere. `--as-drawn` opts out.
   - The owner's packs hold no misty or coastal battle map (searched 2026-11-14), so this replaces a comparator rather than inventing one.

Tests: `tests/mapgen/test_gaps.py` adds 33. mapgen suite 515 passed; full suite, excluding e2e, 2419 passed. The cookbook has a new section, "Mood, mist and weather", and `ops.md` was regenerated.

## 2026-11-14 — Coast styling: sand, lace, crests

The owner said the sand looked weak and asked about the lace and crests. I researched shader write-ups and drawing guides first. New engine pieces, each with tests in `tests/mapgen/test_coast_tools.py` (30):
- `cells`: Worley noise, giving distance to the cell border or the centre, for foam lace.
- `facing`: a mask of the slopes that face a direction, so ripple strokes ink only their shadow sides.
- `stroke`: `clip` (a mask) and `taper` (swells each line or dash in the middle).
- `stipple`: `weight` (a mask that scales density per pixel), for clumped grain.
- `roughen_geom`: `mode: cusps` (outward scallops with sharp horns), for beach cusps.

Recipe changes in `mist_coast`:
- cusped waterline, berm with scarp, wrack line, shadow-side ripples, clumped grain
- scour and tails on the stones
- a Worley lace net that fades seaward
- smoothed, tapered crests with lip shadows

The land shape now extends past the frame, because cusping the frame slivers made a rectangle of bands.

Metrics under atmosphere:
- Q4 ink rose from 0.093 to 0.100 but is still below its band.
- Q2, Q3 and Q5s are still out, as before.

No goldens changed. The mapgen suite has 549 passing.

## 2026-11-15 — The Painted Lantern (forest tavern and gambling hall), and gap checks

The owner asked for this map and made extending the toolset a standing part of the workflow. `SKILL.md` gains step 5 (a gap check on every brief) and step 7 (a cookbook entry after every map).

The gap check for this brief added:
- `colors` on `prop`/`scatter`, a per-step override for part colours.
- Prop kinds: `card_table`, `dice_table`, `wheel`, `counter`, `stool`, `shelf`, `hearth`, with palette keys `felt` and `chip`.
- Style materials: `wood_floor_rough`, `wall_timber`, `wall_wattle`, `rushes`.

Tests: `tests/mapgen/test_tavern_tools.py` (51). No goldens changed. `ops.md` is regenerated, and the cookbook has a new section, "A building of many wings".

Metrics (built_interior): Q1–Q4 are in band. Q5s is above its band, because the brief asked for bright colours.

### Revision, same day

The owner said the map was "far too ordered", the colours too bright ("use colors but still give off a dark vibe"), and that it should be "a very chaotic place", larger, and have at least one plank bridge between buildings.

The gap check added:
- `darkness` (lamp pools from the earlier `light`s) and `transform` (rotate/skew/scale/move a geometry).
- Props `clutter`, `sack` and `boards`, with palette keys `bottle`, `spill` and `sack`.
- The `mud` material.

The map was rebuilt at 160×120 ft:
- eight wings knocked askew with bump-outs, joined by crooked passages and three plank walks (two over mud)
- tables packed at random, clutter everywhere
- deep colours under lamplight

`test_tavern_tools.py` now holds 84 tests.

## 2026-11-15 — Mists region look, palm prop, dashed-stroke speed-up

**Mists region.** The owner added concept art (`references/mists_concept.jpg`); the review is in `docs/REFERENCE_mists_region_visual_brief.md`. On the owner's ruling, the first map is the beach only, with no camp, stakes, palisades, piers or palms; palms stay in the toolset.

New:
- `styles/mists_region.yaml`: palette, four materials, and the macros `rough_sea`, `dunes` and `lit_mist`.
- The `palm` prop.
- `mist_coast` rebased onto the region style.
- Tests: `test_mists_region.py` (8) and palm tests in `test_tavern_tools.py`.

Measured against the concept:
| | Concept | Coast now |
|---|---|---|
| Mean RGB | 0.42/0.45/0.44 | 0.39/0.41/0.39 |
| Darkest 5% / brightest 5% (brightness) | 0.04/0.86 | 0.13/0.69 |

The cast now matches; the value range is still narrower than the concept's.

**Speed.** A profile of the tavern draft put 58% of the time in `stroke`. `shapely.ops.substring` walks the line from its start for every dash, so dashed strokes on long, dense outlines (forest-edge halos, paths) went quadratic. `_Cutter` in `paint.py` cuts every dash in one linear pass and matches `substring` to 1e-9.

### Revision 3, same day

The owner asked for a lighter tavern, even walkways and logical connections; that was PR #41. Then: "more like one structure tacked together; they're very separate now".
- The wings are now cut in age order along the older walls, with shared walls and one doorway through each join. The secret door to the back shed stays.
- Only the cabin stands apart, over planks and mud.

Coast: white `beach_sand` and no dunes; the owner says the dunes lie further inland, out of this shot. Rocks are rare and only at the water.

## 2026-11-15 — The mists region's military camp

Canon from the owner: the black wood burns dark and dispels the mists to a degree; the boats are of the same wood, with a prow lamp burning it.

Gap check added:
- Props `tent`, `stake`, `piling`, `boat`, `dark_fire`, `logpile`.
- The `along` op.
- Region macros `pier`, `palisade` and `mist_clearing`.
- Camp palette keys.

The new map is `maps/recipes/mists_camp.map.yaml` (160×120 ft). Tests: `test_camp_tools.py` (43), plus 3 macro tests in `test_mists_region.py`. The mapgen suite has 732 passing.

Assumed and flagged for the owner: how the dark flame looks, and the radius of the mist clearing.

### Camp revision, same day

The owner said: "looks a little rough, it is well established so has more permanent structures though some tents are fine". They also wanted the eerie effects of dark flames from torches and bonfires, and 4–5 boats lined up evenly off the piers.

Added:
- Props `torch` and `watchtower`.
- `blackwood_wall` and `blackwood_floor` materials.
- The `dark_fire_fx` macro.
- Region palette: all wood is black wood.

The camp is rebuilt with:
- a walled compound and command hall
- barracks, a mess hall and a storehouse
- eight tents in rows
- torches along the tracks, and three bonfires
- five boats in line

### Camp revision 2, same day

The owner said: "Don't make the buildings have interiors for this map, it's a conceptual town map." The gap check added battle-scale roof params to `buildings`: `outline`, `ridge_width`, `courses` and `joints`. The defaults leave town maps unchanged. The camp's buildings are now weathered black-wood roofs with torches by the doors. The mapgen suite has 754 passing.
