# Review: DM suite phase 1 (compendium), branch feat/dmsuite-p1-compendium

Scope: `compendium/index.py`, `packs.py`, `server/routes/compendium.py`, the four Svelte components and
`lib/fmt.ts`. Every finding below was run from `software/` with scratch tests (fixtures from
`tests/dmsuite/conftest.py`, helpers from `test_packs.py`). Scratch scripts are outside the repo, in
`/tmp/claude-0/s/545933634910/scratchpad/rv/` (`test_rv.py`, `race.py`) and `.../dice_chk.py`.

Checked and found sound: no pack path traversal (names, kinds and slugs are regex-checked, and writes go to
`packs/<name>.yaml` only; `..%2F` is refused); YAML is read with `safe_load` and dumped with `safe_dump`;
members-only and GM-only checks are present on every campaign route; a pack in campaign A is invisible to
campaign B through search, get and the global route; there is no `{@html}` anywhere, so pack text is
escaped by Svelte; no FTS5 query syntax gets through `_fts_query` (`"`, `AND`, `NEAR`, `*`, `_`, `'`, CJK,
200-character input all return 200). Every SRD `attack_bonus`, ability modifier, monster `damage_dice`,
`hit_points_roll` and equipment `damage_dice` parses with `dice.parse` (0 failures); the only parse
failures are in spell damage, see C2.

## Important

### C1. One malformed pack entry makes every compendium request for the campaign a 500, and the GM API can create it
`compendium/index.py:47,52-53` (`facets()`), `packs.py:196-208` (`validate`), `packs.py:241-255` (`ensure`),
`routes/compendium.py:392-399` (`put_entry` takes any `data` dict).
Failing input: `PUT /api/campaigns/{cid}/packs/homebrew/entries/monster/bad` with
`{"name":"Bad","data":{"challenge_rating":"lots"}}` returns 200. After that, `GET .../compendium?q=goblin`
and `GET .../packs` raise `ValueError: Invalid literal for Fraction: 'lots'` for the player and the DM alike.
Same with `"1/0"` (ZeroDivisionError), `[1]` (ValueError), `"1e999"` (OverflowError). A hand-edited pack
file with `data: {found: 2020-01-01}` (YAML date) raises `TypeError: Object of type date is not JSON
serializable` in `Compendium.add`. A spell with `school: "evocation"` (a string, not a mapping) or
`level: "x"` fails the same way in `facets()`.
Observed: `ensure()` has already run `drop_campaign`, so the exception leaves the signature unset and
every request retries and fails; the pack status route that would show the error also fails. The only way
out is a DELETE of that exact entry (which does work) or editing the file. Expected: `validate()` (or a
try around each `add`) turns this into an entry error in the `errors` list, like the other bad entries.
Fix: call `facets()` and `json.dumps` inside `validate`/`read_pack` under try/except, report the entry as
bad; run `validate` in `put_entry` and return 422.

### C2. Spell damage buttons never render: SRD `damage` is a list, the card reads it as an object
`web/src/components/SpellCard.svelte:96` (`d.damage?.damage_at_slot_level ?? d.damage?.damage_at_character_level`).
In the bundled data, `damage` is a list of `{damage_type, damage_at_slot_level | damage_at_character_level}`
for all 63 damaging spells (Fireball: `[{"damage_type":..., "damage_at_slot_level": {"3":"8d6",...}}]`).
`list.damage_at_slot_level` is undefined, so `slotDamage` is always empty: no Fireball, Fire Bolt or Magic
Missile roll button appears. The e2e test only checks the card renders.
Fix: iterate `list(d.damage)` and read both keys per item. When you do, two spells produce expressions the
parser rejects (the 269 slot/level values were all run): Flame Strike `4d6 OR 5d6`, `4d6 OR 6d6`,
`4d6 OR 7d6`, `4d6 OR 8d6` and Spiritual Weapon `1d8 + MOD` .. `4d8 + MOD` (`parse` raises DiceError). Hide
the button or strip ` OR ...` and substitute MOD for those, or catch the DiceError and show a message in
the card rather than only in the page-level error.

### C3. A pack reload is not atomic: searches during it return SRD entries the pack should replace, or lose pack entries
`packs.py:244-256` (`ensure`: `drop_campaign` then N separate `add` calls, no lock shared with readers),
`packs.py:258-265` (`search_merged` reads `packs.index` and the shadow set in two separate lock sections).
Failing input: a pack with a `goblin` override plus 300 other entries; one thread calls `os.utime` on the
file and `ensure()` in a loop, another calls `search_merged(..., "goblin", kind="monster")`. In 5 s, 56 of
84 searches returned the un-overridden SRD Goblin (script `rv/race.py`). Any GM save, or any editor
touching the file, does this for every member searching at that moment. The reverse happens too: pack-only
entries vanish for a moment (a 404 on `/compendium/{kind}/{slug}` for an entry the table was just looking at).
Expected: readers see the old or the new set, never a half. Fix: build the new rows in a fresh `Compendium`
(or a temporary list) and swap under one lock; or make `drop_campaign`+adds one transaction held under
`index.lock`, and take the same lock in `search_merged` across both reads.

### C4. Concurrent GM writes lose entries and crash (shared temp file, unlocked read-modify-write)
`packs.py:268-283` (`write_entry`), `routes/compendium.py:391-399`.
Failing input: 20 threads each `PUT .../packs/homebrew/entries/monster/m{i}` as the DM. Observed: 11 of 20
requests failed (7x `FileNotFoundError`, 3x `yaml ScannerError` from reading a half-written file) and only 6
entries survived in the pack; the other successful PUTs were silently overwritten. The temp name is the
same for every writer (`homebrew.yaml.tmp`), and nothing serializes the load, edit and replace. A DM and a
co-DM editing at once will hit this.
Fix: hold `store.lock` (or a per-pack lock) around `write_entry`, and write to a unique temp name
(`tempfile.NamedTemporaryFile(dir=..., delete=False)`).

### C5. Players and spectators can search and read every pack entry, including GM prep (design call)
`routes/compendium.py:348-366` (`require_role(..., ANY)` on search and entry).
Failing input: as DM, `PUT .../packs/secret/entries/monster/final-boss` with `{"name":"Final Boss",...}`;
as the player and as the spectator, `GET .../compendium?q=final` returns `Final Boss`, and
`GET .../compendium/monster/final-boss` returns the full stat block, with source `pack:secret`. DESIGN D-S4
says the server filters DM-only material and the browser only draws. Packs are also where unrevealed
encounter monsters would be typed. If the intent is "packs are shared homebrew" this is fine, but then say
so; otherwise a pack or an entry needs a visibility flag, with non-GM members seeing only the SRD plus
entries marked `visible: true`. I'd treat this as Important until the owner rules, since the BRIEF says the
Val'loh pack is private setting material that mixes player-facing and DM-only content.

## Nits

### C6. Pack hits are always listed before SRD hits, so a partial pack match beats an exact SRD match
`packs.py:258-265`. A pack with `Goblin Whisperer`: `GET .../compendium?q=goblin` returns
`[Goblin Whisperer (pack), Goblin, Goblin, ...]`; the exact-name SRD Goblin is second. The exact-name and
kind ordering in `Compendium.search` is applied per index, then the lists are concatenated. Fix: merge the
two lists by the same sort key (pack hits win only on equal slug).

### C7. Shadowed SRD hits use up the limit, so the merged search can return fewer rows than exist (even none)
`packs.py:260-265`. A pack entry `slug: goblin, name: Gobbo` (renamed, so it doesn't match "goblin"):
`GET .../compendium?q=goblin&limit=1` returns `[]` for that campaign; without the pack it returns `goblin`.
At `limit=50` the campaign gets 12 hits where the other campaign gets 13. `srd.search(limit=limit)` truncates
before the shadow filter runs. In the UI (`limit=60`) any query with more than 60 SRD matches loses rows
whenever the pack shadows one. Fix: pass the shadow set into `search` (an `exclude` argument applied before
the limit), or over-fetch by `len(shadowed)`.

### C8. Exact-name boost misses names with hyphens or punctuation
`index.py:131-133`. `wanted` is built from `[\w']+` words joined by spaces, so `half-orc` becomes
`half orc` and never equals the name `half-orc`. `GET /api/compendium?q=half-orc` returns `Reincarnate`
first and `Half-Orc` second. Same for any name with a hyphen or comma (`Half-Elf`, `Dragon, Red`). Fix:
compare normalised forms of both sides (`" ".join(re.findall(..., name.lower()))`).

### C9. Filters are inconsistent about case
`index.py:142-146`. `type` and `rarity` are lowercased; `school` and `class` and `category` are not, so
`?school=Evocation` and `?class=Wizard` return nothing while `?type=Undead` works.

### C10. A deleted or replaced pack file during `ensure`/`write_entry` is an unhandled 500
`packs.py:243` (`p.stat()` after `files()`), `packs.py:214` (`path.read_text`). Deleting the file between the
glob and the stat raises `FileNotFoundError` (shown with `files()` then `unlink()`); a directory named
`x.yaml` raises `IsADirectoryError` for every request. Also `write_entry` (`packs.py:273`) doesn't catch
`yaml.YAMLError`: PUT on a pack file containing `entries: [` is a 500 (ParserError), so a broken file can't be
repaired from the UI. And a pack file whose top level is a list is replaced wholesale on the next PUT
(`- precious\n- list\n` became `pack: homebrew\nentries: [...]`): data loss without a warning. Fix: catch
OSError in `ensure` and treat as "no file"; in `write_entry` refuse with 409 when the existing file can't be
parsed as a mapping.

### C11. `PACK_NAME`/`SLUG` use `$` with `match`, which accepts a trailing newline
`packs.py:192-193`. `PUT .../packs/evil%0A/entries/monster/x%0A` returns 200 and creates `packs/evil\n.yaml`
containing `slug: "x\n\n"`. It stays inside `packs/` (no traversal), but the names are junk, and the slug in
the file would fail `validate` on reload, so the entry is silently dropped. Fix: `re.fullmatch` (or `\Z`).

### C12. No size or depth cap on a pack write
`routes/compendium.py:374-397`. A GM PUT with a 5 MB `desc` returns 200 after 4.4 s and is kept in the
index; nested data 400 levels deep returns a 500 (`RecursionError` in `yaml.safe_dump`). GM-only, so low
risk, but one request body limit (say 256 KB) and a depth check in `validate` would close it.

### C13. Frontend: every roll sent from the compendium closes the compendium
`web/src/pages/CampaignPage.svelte` (`rollFrom` sets `tab = "table"`) with `{#if tab === "compendium"}`
unmounting `Compendium`. After one attack roll the search text, hit list and open card are gone, so a DM
can't click attack then damage. Not demonstrated in a browser, read from the code. Also `Compendium.svelte`
`search()` has no abort or sequence check, so a slow earlier response can overwrite newer hits.

## Pre-existing
None found in the files this change touches. The `security_headers` middleware at `main.py:31` is in the
traceback of the 500s above but is Phase 0 code and behaves correctly.

## Outcomes (2026-12-15)

All thirteen are addressed, with regression tests in `software/tests/dmsuite/test_review_p1_compendium.py`.
- **C1:** `validate` runs the facet reader and a strict JSON dump. A bad CR, a bad spell level or a YAML
  date becomes an entry error, and the GM write route returns 422 for one.
- **C2:** spell cards read `damage` as the list it is. Roll buttons appear only for expressions the roller
  accepts. Flame Strike's "OR" and Spiritual Weapon's "+ MOD" show as text. The browser flow checks
  Fireball's level-3 button.
- **C3:** a reload builds the new rows first and swaps them in under the index lock (`replace_campaign`).
  The index lock is re-entrant, and a merged search holds it across both reads.
- **C4:** pack writes are serialised by a store lock and written through a unique temp file, then renamed.
- **C5 (design call, made pending the owner's ruling):** packs carry `audience: gm | all`, and gm is the
  default. Players and spectators see only `all` packs. GMs see every pack. Character sheets resolve every
  pack on the server whatever its audience.
- **C6:** merged results put exact name matches first across packs and the SRD.
- **C7:** the SRD part of a merged search asks for `limit + shadowed` rows.
- **C8:** exact-name matching normalises punctuation, so "half-orc" ranks the Half-Orc first.
- **C9:** the school, class, category and rarity filters ignore case.
- **C10:** a file that vanishes or can't be read is skipped or reported. A write over a file that isn't a
  readable pack is refused with 409, and the file is left untouched.
- **C11:** names and slugs use `fullmatch`.
- **C12:** an entry over 64 KB is refused.
- **C13:** a roll from a card no longer switches tabs; a "rolled: …" note shows instead. Only the newest
  search's answer is applied.

Verified with `python -m dmsuite check`: the frontend checks and build, 189 pytest tests, and the browser
flow, which then passed three times in a row.
