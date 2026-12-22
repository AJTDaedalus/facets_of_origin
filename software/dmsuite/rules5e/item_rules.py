"""What the SRD's magic items do to a sheet's numbers, as tables keyed by SRD slug (TASKS T7.1, T7.2, T7.5; P7-D3).

Nothing here reads an item's prose: the tables were written once from the SRD 5.1 text (CC BY 4.0), and tests pin
them to it. A pack's item carries its own `effects`, `attunement`, `charges` and `recharge` (rules5e.packschema),
and a pack entry that replaces an SRD item keeps the SRD's row for whatever it leaves out.

An effect that hangs on something the server can't see (Arrow-Catching Shield's ranged attacks, the ruby in a Helm
of Brilliance, Rod of Alertness's light) isn't here. It stays text on the item's card.
"""
import random
import re

DAWN = 6 * 60                       # dawn is 6:00 on the campaign clock
DAY = 24 * 60

_ability_items = {"agility": "dex", "fortitude": "con", "insight": "wis", "intellect": "int", "leadership": "cha",
                  "strength": "str"}
_dragons = {"black": "acid", "blue": "lightning", "brass": "fire", "bronze": "lightning", "copper": "acid",
            "gold": "fire", "green": "poison", "red": "fire", "silver": "cold", "white": "cold"}
_resist = ("acid", "cold", "fire", "force", "lightning", "necrotic", "poison", "psychic", "radiant", "thunder")

# The keys are the schema's (packschema.EFFECTS_KEYS), and `when` is what has to be true on the sheet.
EFFECTS: dict[str, dict] = {
    # armour class and saves
    "cloak-of-protection": {"ac": 1, "saves": 1},
    "ring-of-protection": {"ac": 1, "saves": 1},
    "staff-of-power": {"ac": 2, "saves": 2, "spell_attack": 2},
    "ioun-stone-of-protection": {"ac": 1},
    "robe-of-stars": {"saves": 1},
    "luck-blade": {"saves": 1},
    "stone-of-good-luck-luckstone": {"checks": 1, "saves": 1},
    "bracers-of-defense": {"ac": 2, "when": ["unarmored", "no_shield"]},
    "robe-of-the-archmagi": {"unarmored_ac": {"base": 15, "add": ["dex"]}, "spell_dc": 2, "spell_attack": 2},
    # magic armour adds to the armour picked on the sheet
    **{f"armor-{n}": {"ac": n, "when": "armored"} for n in (1, 2, 3)},
    "demon-armor": {"ac": 1, "when": "armored"},
    "dwarven-plate": {"ac": 2, "when": "armored"},
    "elven-chain": {"ac": 1, "when": "armored"},
    "glamoured-studded-leather-armor": {"ac": 1, "when": "armored"},
    "dragon-scale-mail": {"ac": 1, "when": "armored"},
    **{f"dragon-scale-mail-{c}": {"ac": 1, "resist": [t], "when": "armored"} for c, t in _dragons.items()},
    # ability scores
    "amulet-of-health": {"ability_set": {"con": 19}},
    "gauntlets-of-ogre-power": {"ability_set": {"str": 19}},
    "headband-of-intellect": {"ability_set": {"int": 19}},
    **{f"belt-of-giant-strength-{g}": {"ability_set": {"str": n}} for g, n in (
        ("hill", 21), ("stone", 23), ("frost", 23), ("fire", 25), ("cloud", 27), ("storm", 29))},
    "belt-of-dwarvenkind": {"ability_add": {"con": 2}, "resist": ["poison"]},
    **{f"ioun-stone-of-{k}": {"ability_add": {a: 2}} for k, a in _ability_items.items()},
    "ioun-stone-of-mastery": {"pb": 1},
    # speed
    "boots-of-striding-and-springing": {"speed_min": 30},
    # resistances
    **{f"ring-of-resistance-{t}": {"resist": [t]} for t in _resist},
    "ring-of-warmth": {"resist": ["cold"]},
    "brooch-of-shielding": {"resist": ["force"]},
    "boots-of-the-winterlands": {"resist": ["cold"]},
    "cloak-of-arachnida": {"resist": ["poison"]},
    "frost-brand": {"resist": ["fire"]},
    "staff-of-fire": {"resist": ["fire"]},
    "staff-of-frost": {"resist": ["cold"]},
    "ring-of-elemental-command-fire": {"resist": ["fire"]},
    # spell attacks
    **{f"wand-of-the-war-mage-{n}": {"spell_attack": n} for n in (1, 2, 3)},
    "staff-of-the-magi": {"spell_attack": 2},
    "staff-of-the-woodlands": {"spell_attack": 2},
    "talisman-of-pure-good": {"spell_attack": 2},
    "talisman-of-ultimate-evil": {"spell_attack": 2},
}

ATTUNEMENT = frozenset({
    "amulet-of-health", "amulet-of-proof-against-detection-and-location", "amulet-of-the-planes", "animated-shield",
    "armor-of-invulnerability", "armor-of-resistance", "armor-of-vulnerability", "arrow-catching-shield",
    "belt-of-dwarvenkind", "belt-of-giant-strength", "belt-of-giant-strength-cloud", "belt-of-giant-strength-fire",
    "belt-of-giant-strength-frost", "belt-of-giant-strength-hill", "belt-of-giant-strength-stone",
    "belt-of-giant-strength-storm", "berserker-axe", "boots-of-levitation", "boots-of-speed",
    "boots-of-striding-and-springing", "boots-of-the-winterlands", "bracers-of-archery", "bracers-of-defense",
    "brooch-of-shielding", "candle-of-invocation", "cloak-of-arachnida", "cloak-of-displacement",
    "cloak-of-elvenkind", "cloak-of-protection", "cloak-of-the-bat", "crystal-ball", "crystal-ball-of-mind-reading",
    "crystal-ball-of-telepathy", "crystal-ball-of-true-seeing", "cube-of-force", "dancing-sword", "defender",
    "demon-armor", "dragon-scale-mail", "dragon-scale-mail-black", "dragon-scale-mail-blue",
    "dragon-scale-mail-brass", "dragon-scale-mail-bronze", "dragon-scale-mail-copper", "dragon-scale-mail-gold",
    "dragon-scale-mail-green", "dragon-scale-mail-red", "dragon-scale-mail-silver", "dragon-scale-mail-white",
    "dwarven-thrower", "eyes-of-charming", "eyes-of-the-eagle", "flame-tongue", "frost-brand",
    "gauntlets-of-ogre-power", "gem-of-seeing", "gloves-of-missile-snaring", "gloves-of-swimming-and-climbing",
    "hammer-of-thunderbolts", "hat-of-disguise", "headband-of-intellect", "helm-of-brilliance", "helm-of-telepathy",
    "helm-of-teleportation", "holy-avenger", "ioun-stone", "ioun-stone-of-absorption", "ioun-stone-of-agility",
    "ioun-stone-of-awareness", "ioun-stone-of-fortitude", "ioun-stone-of-greater-absorption", "ioun-stone-of-insight",
    "ioun-stone-of-intellect", "ioun-stone-of-leadership", "ioun-stone-of-mastery", "ioun-stone-of-protection",
    "ioun-stone-of-regeneration", "ioun-stone-of-reserve", "ioun-stone-of-strength", "ioun-stone-of-sustenance",
    "luck-blade", "mace-of-disruption", "mace-of-terror", "mantle-of-spell-resistance", "medallion-of-thoughts",
    "necklace-of-adaptation", "necklace-of-prayer-beads", "nine-lives-stealer", "oathbow", "orb-of-dragonkind",
    "pearl-of-power", "periapt-of-wound-closure", "pipes-of-the-sewers", "plate-armor-of-etherealness",
    "ring-of-djinni-summoning", "ring-of-elemental-command", "ring-of-elemental-command-air",
    "ring-of-elemental-command-earth", "ring-of-elemental-command-fire", "ring-of-elemental-command-water",
    "ring-of-evasion", "ring-of-feather-falling", "ring-of-free-action", "ring-of-invisibility", "ring-of-jumping",
    "ring-of-mind-shielding", "ring-of-protection", "ring-of-regeneration", "ring-of-resistance",
    "ring-of-resistance-acid", "ring-of-resistance-cold", "ring-of-resistance-fire", "ring-of-resistance-force",
    "ring-of-resistance-lightning", "ring-of-resistance-necrotic", "ring-of-resistance-poison",
    "ring-of-resistance-psychic", "ring-of-resistance-radiant", "ring-of-resistance-thunder",
    "ring-of-shooting-stars", "ring-of-spell-storing", "ring-of-spell-turning", "ring-of-telekinesis",
    "ring-of-the-ram", "ring-of-warmth", "ring-of-x-ray-vision", "robe-of-eyes", "robe-of-scintillating-colors",
    "robe-of-stars", "robe-of-the-archmagi", "rod-of-absorption", "rod-of-alertness", "rod-of-lordly-might",
    "rod-of-rulership", "scarab-of-protection", "scimitar-of-speed", "shield-of-missile-attraction",
    "slippers-of-spider-climbing", "spellguard-shield", "staff-of-charming", "staff-of-fire", "staff-of-frost",
    "staff-of-healing", "staff-of-power", "staff-of-striking", "staff-of-swarming-insects", "staff-of-the-magi",
    "staff-of-the-python", "staff-of-the-woodlands", "staff-of-thunder-and-lightning", "staff-of-withering",
    "stone-of-good-luck-luckstone", "sun-blade", "sword-of-life-stealing", "sword-of-sharpness", "sword-of-wounding",
    "talisman-of-pure-good", "talisman-of-the-sphere", "talisman-of-ultimate-evil", "trident-of-fish-command",
    "vorpal-sword", "wand-of-binding", "wand-of-enemy-detection", "wand-of-fear", "wand-of-fireballs",
    "wand-of-lightning-bolts", "wand-of-paralysis", "wand-of-polymorph", "wand-of-the-war-mage",
    "wand-of-the-war-mage-1", "wand-of-the-war-mage-2", "wand-of-the-war-mage-3", "wand-of-web", "wand-of-wonder",
    "winged-boots", "wings-of-flying"
})

# How many charges, and the dice that come back at dawn: "all", or None for an item that never regains them
CHARGES = {
    **{k: (3, "1d3") for k in (
        "cubic-gate", "gem-of-seeing", "helm-of-teleportation", "mace-of-terror", "medallion-of-thoughts",
        "pipes-of-haunting", "pipes-of-the-sewers", "ring-of-animal-influence", "ring-of-evasion", "ring-of-the-ram",
        "robe-of-scintillating-colors", "staff-of-withering", "trident-of-fish-command", "wand-of-magic-detection",
        "wand-of-secrets")},
    **{k: (3, None) for k in (
        "ring-of-three-wishes",)},
    **{k: (3, "all") for k in (
        "eyes-of-charming",)},
    **{k: (5, "1d4+1") for k in (
        "hammer-of-thunderbolts", "ring-of-elemental-command", "ring-of-elemental-command-air",
        "ring-of-elemental-command-earth", "ring-of-elemental-command-fire", "ring-of-elemental-command-water")},
    **{k: (6, "1d6") for k in (
        "ring-of-shooting-stars",)},
    **{k: (6, None) for k in (
        "talisman-of-ultimate-evil",)},
    **{k: (7, "1d4+3") for k in (
        "orb-of-dragonkind",)},
    **{k: (7, "1d6+1") for k in (
        "wand-of-binding", "wand-of-enemy-detection", "wand-of-fear", "wand-of-fireballs", "wand-of-lightning-bolts",
        "wand-of-magic-missiles", "wand-of-paralysis", "wand-of-polymorph", "wand-of-web", "wand-of-wonder")},
    **{k: (7, None) for k in (
        "talisman-of-pure-good",)},
    **{k: (10, "1d6+4") for k in (
        "staff-of-fire", "staff-of-frost", "staff-of-healing", "staff-of-striking", "staff-of-swarming-insects",
        "staff-of-the-woodlands")},
    **{k: (10, "1d8+2") for k in (
        "staff-of-charming",)},
    **{k: (12, None) for k in (
        "scarab-of-protection",)},
    **{k: (20, "2d8+4") for k in (
        "staff-of-power",)},
    **{k: (36, "1d20") for k in (
        "cube-of-force",)},
    **{k: (50, "4d6+2") for k in (
        "staff-of-the-magi",)},
    **{k: (50, None) for k in (
        "gem-of-brightness",)},
}


def needs_attunement(slug: str, data: dict | None) -> bool:
    return slug in ATTUNEMENT or bool((data or {}).get("attunement"))


def effects_of(slug: str, data: dict | None) -> dict:
    """A pack item's own effects, or the SRD row."""
    own = (data or {}).get("effects")
    return own if isinstance(own, dict) else EFFECTS.get(slug, {})


def recharge_dice(text) -> str | None:
    """The dice at the front of a pack's `recharge` ("1d6 + 4 daily at dawn"): "1d6+4", a number, or "all"."""
    if not isinstance(text, str):
        return None
    m = re.match(r"\s*(all\b|\d{1,2}d\d{1,3}(?:\s*\+\s*\d{1,3})?|\d{1,3}\b)", text, re.I)
    return re.sub(r"\s", "", m.group(1)).lower() if m else None


def charges_of(slug: str, data: dict | None) -> tuple[int, str | None] | None:
    """(how many charges, the dice that come back at dawn), or None for an item without them."""
    n = (data or {}).get("charges")
    if isinstance(n, int) and not isinstance(n, bool) and 0 < n <= 999:
        srd = CHARGES.get(slug, (None, None))[1]
        return n, recharge_dice((data or {}).get("recharge")) or srd
    return CHARGES.get(slug)


def dawns_between(before: int, after: int) -> int:
    """How many times the clock (minutes since any midnight) reaches 6:00 going from `before` to `after`."""
    return max(0, (after - DAWN) // DAY - (before - DAWN) // DAY)


def after_dawns(used: int, dice: str | None, dawns: int, rng: random.Random) -> int:
    """Charges still spent after that many dawns, each rolling the item's own dice."""
    if not dice or dawns <= 0:
        return used
    if dice == "all":
        return 0
    m = re.fullmatch(r"(\d+)(?:d(\d+)(?:\+(\d+))?)?", dice)
    if not m:
        return used
    n, sides, plus = int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0)
    if (n if not sides else n + plus) <= 0:
        return used
    for _ in range(dawns):
        if used <= 0:
            break
        used -= sum(rng.randint(1, sides) for _ in range(n)) + plus if sides else n
    return max(0, used)
