"""Fetch the SRD 5.1 (2014) data set into dmsuite/compendium/srd51/ (TASKS T1.1).

The JSON comes from the 5e-bits project (MIT-licensed structure) at a pinned commit; the content is the
System Reference Document 5.1, used under CC BY 4.0. Each file's SHA-256 is written to SOURCE.md, and a
test checks the bundled files against it, so the data can't drift without a deliberate re-fetch.

    cd software && python -m dmsuite.compendium.fetch_srd [--commit SHA]
"""
import argparse
import hashlib
import re
import urllib.request
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "srd51"
REPO = "5e-bits/5e-srd-api"
PIN = "ed73ede71b4466780fc608ef93e1a610b66ec811"
FOLDER = "packages/5e-database/src/2014/en"
FILES = [f"5e-SRD-{n}.json" for n in (
    "Ability-Scores", "Alignments", "Backgrounds", "Classes", "Conditions", "Damage-Types", "Equipment-Categories",
    "Equipment", "Feats", "Features", "Languages", "Levels", "Magic-Items", "Magic-Schools", "Monsters",
    "Proficiencies", "Races", "Rules", "Skills", "Spells", "Subclasses", "Subraces", "Traits", "Weapon-Properties")]

ATTRIBUTION = """This work includes material taken from the System Reference Document 5.1 ("SRD 5.1") by Wizards of
the Coast LLC and available at https://dnd.wizards.com/resources/systems-reference-document. The SRD 5.1 is
licensed under the Creative Commons Attribution 4.0 International License available at
https://creativecommons.org/licenses/by/4.0/legalcode."""


def read_manifest() -> dict[str, str]:
    text = (DATA_DIR / "SOURCE.md").read_text(encoding="utf-8")
    return dict(re.findall(r"^\| `([^`]+)` \| `([0-9a-f]{64})` \|", text, re.M))


def fetch(commit: str = PIN) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in FILES:
        url = f"https://raw.githubusercontent.com/{REPO}/{commit}/{FOLDER}/{name}"
        with urllib.request.urlopen(url, timeout=60) as r:
            data = r.read()
        (DATA_DIR / name).write_bytes(data)
        rows.append(f"| `{name}` | `{hashlib.sha256(data).hexdigest()}` |")
        print(f"{name}: {len(data) // 1024} KB")
    (DATA_DIR / "SOURCE.md").write_text(
        "# SRD 5.1 data\n\n"
        f"Fetched by `python -m dmsuite.compendium.fetch_srd` from https://github.com/{REPO}, commit `{commit}`,\n"
        f"folder `{FOLDER}`. The JSON structure is the 5e-bits project's, under the MIT licence.\n\n"
        "## Licence of the content\n\n" + ATTRIBUTION + "\n\n"
        "## Files\n\n| File | SHA-256 |\n|---|---|\n" + "\n".join(rows) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--commit", default=PIN)
    fetch(p.parse_args().commit)
