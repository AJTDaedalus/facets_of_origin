"""T1.1: the bundled SRD 5.1 data matches its pinned source and carries its licence."""
import hashlib
import json
import re

from dmsuite.compendium.fetch_srd import DATA_DIR, FILES, read_manifest

ATTRIBUTION = "Creative Commons Attribution 4.0"


def test_every_file_present_and_matching_its_recorded_hash():
    manifest = read_manifest()
    assert set(manifest) == set(FILES)
    for name, digest in manifest.items():
        assert hashlib.sha256((DATA_DIR / name).read_bytes()).hexdigest() == digest, name


def test_source_records_commit_and_attribution():
    text = (DATA_DIR / "SOURCE.md").read_text(encoding="utf-8")
    assert re.search(r"commit `[0-9a-f]{40}`", text)
    assert "System Reference Document 5.1" in text and ATTRIBUTION in text


def test_files_parse_and_have_content():
    counts = {name: len(json.loads((DATA_DIR / name).read_text(encoding="utf-8"))) for name in FILES}
    assert counts["5e-SRD-Monsters.json"] > 300 and counts["5e-SRD-Spells.json"] > 300
    assert counts["5e-SRD-Conditions.json"] == 15
