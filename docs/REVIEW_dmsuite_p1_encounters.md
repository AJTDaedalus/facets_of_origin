# Review: dmsuite P1 encounters (feat/dmsuite-p1-encounters)

Probed with throwaway tests against the `world` fixture (removed afterwards). Checked and found sound: slug
regex with `fullmatch` (`..%2Fx` and trailing newline are refused), GM-only on all four routes, the
read-only check on PUT and DELETE, atomic write via `os.replace`, SRD fractional CRs (goblin 50 XP, rat 10, kobold 25).

## N1 Important: bad pack `xp` gives an unhandled 500 on GET
`server/routes/encounters.py:64` (`int(d.get("xp", 0) or 0)`). Pack monster with `data: {xp: "1,100"}` or
`{xp: [1]}`: PUT returns 200 (it only checks the slug exists), then GET raises `ValueError` / `TypeError`, which is a 500. Expected a
readable error or xp treated as unknown. Fix: parse in a helper that returns None on bad input and flags the row.

## N2 Important: one bad file or bad sheet breaks the whole list (and every GET)
`routes/encounters.py:58` (`party()`), `:91-100` (`listing`). The loop only catches `HTTPException`.
(a) A character whose stored sheet fails `Sheet.model_validate` (tested: `classes: []`) makes `/encounters` and
`/encounters/{slug}` raise `ValidationError` (500) for every encounter, even ones with their own `party_levels`
(`party()` is only called when there's no override, so those survive; the list and all others die).
(b) Hand-edited `party_levels: [0]` or `[25]` in a YAML file: `Encounter` validates the list as plain ints, `E.budget` raises
`ValueError`, uncaught. In `listing` this 500s the entire list, not one error row. Fix: constrain `party_levels`
items to 1..20 in the model (`list[Annotated[int, Field(ge=1, le=20)]]`), skip or report unreadable sheets in
`party()`, and catch `Exception` per row in `listing`.

## N3 Important: pack monster without `xp` counts as 0 XP, silently
`routes/encounters.py:64`. Pack `data: {challenge_rating: 3}` saves fine and evaluates to `xp: 0`, `missing: false`, total 0, rating
"trivial". Expected: derive XP from the CR (the 2024 CR table) or flag it. Related: negative `xp: -500`
is accepted and gives `total_xp: -1000`. Fix: CR to XP table fallback, and reject or clamp negatives.

## N4 Important: reopening an encounter drops its saved party override
`Encounters.svelte:41` (`partyText = ""` in `open`) with `routes/encounters.py:67` (response `party_levels` is
the effective levels, not the stored override). Save an encounter with `party_levels: [5,5]`, open it, edit the
notes, Save: the PUT sends `party_levels: null`, the file loses the override and the rating changes to the
campaign's characters. Fix: return the stored override separately (`party_override`) and prefill `partyText` from it.

## N5 Important: a new encounter silently overwrites an existing one with the same slug
`Encounters.svelte:46` (`slug || slugify(name)`) and `PUT` has no existence check. Click "New encounter",
name it "Ford Ambush" when `ford-ambush.yaml` exists, Save: the old file is replaced without warning. Fix: for a
new encounter check the list (or add `If-None-Match`/create-only semantics) and suffix `-2`.

## N6 Nit: names that slugify to empty hit a dead route
`Encounters.svelte:46` `slugify`. Name "日本" or "!!!" gives `""`, so the PUT goes to `/encounters/` and gets 405, shown
as a raw error. Fix: fall back to `encounter`, or disable Save with a message.

## N7 Nit: no concurrency guard beyond a process lock
`routes/encounters.py:~110` (`write_lock` covers PUT only; DELETE doesn't take it; no version check). Two GMs
editing one encounter is last-write-wins with no warning. The lock is per-process, so it doesn't help with several workers. Low
impact for a self-hosted table.

## N8 Nit: links select drops links to missing codex entries
`Encounters.svelte:87` `<select multiple bind:value={links}>`. A saved link whose codex path no longer exists has no
option, so it deselects and is lost on the next Save. Not run in a browser; from Svelte's behaviour.

## N9 Nit: trailing comma in the party box
`Encounters.svelte` `partyText.split(/[ ,]+/).map(Number)`: `"3,3,"` yields `[3,3,0]` and a 422 with a pydantic
message; `"3 3 "` likewise. Fix: `.filter(Boolean)` before `map`.

## Outcomes (2026-12-15)

All nine are addressed. N1–N5 have regression tests in `software/tests/dmsuite/test_review_p1_encounters.py`.
- **N1, N3:** XP is read defensively. A readable, non-negative `xp` wins ("1,100" reads as 1100).
  Otherwise the XP for the monster's CR is used, from a table built from every SRD monster. Otherwise
  the XP shows as "unknown" in the builder instead of silently counting 0.
- **N2:** a character whose sheet doesn't validate is left out of the party. An encounter file with bad
  party levels reports an error in the list without breaking the others.
- **N4:** responses carry `party_override` (the saved levels, or null) beside the effective
  `party_levels`. The builder fills its party box from the override, so saving again keeps it.
- **N5:** a new encounter is saved with `?create=true`, which refuses an existing slug (409) instead of
  overwriting it.
- **Nits:**
  - non-ASCII names get a fallback slug
  - links to entries missing from the book stay listed and saved
  - stray commas in the party box are ignored
  - concurrent saves stay serialised by the process lock and atomic renames

Verified with `python -m dmsuite check`: the frontend checks and build, 314 pytest tests, and the browser
flow, which includes the Phase 1 exit.
