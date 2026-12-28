"""Validation tests for the committed bundled otter images, manifest, and facts."""

import json
from pathlib import Path

from otter_bot.assets import LocalOtterAssetStore
from otter_bot.facts import LocalOtterFactStore

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets" / "otters"
MANIFEST_PATH = REPO_ROOT / "assets" / "manifest.json"
FACTS_PATH = REPO_ROOT / "assets" / "otter_facts.json"

ALL_EXTANT_OTTER_SPECIES = frozenset(
    {
        "Sea Otter",
        "North American River Otter",
        "Eurasian Otter",
        "Giant Otter",
        "Asian Small-Clawed Otter",
        "African Clawless Otter",
        "Congo Clawless Otter",
        "Smooth-Coated Otter",
        "Hairy-Nosed Otter",
        "Spotted-Necked Otter",
        "Neotropical River Otter",
        "Marine Otter",
        "Southern River Otter",
    }
)


def test_bundled_otter_assets_and_manifest_are_valid_and_in_sync() -> None:
    store = LocalOtterAssetStore(ASSETS_DIR, manifest_path=MANIFEST_PATH)
    assert store.count() >= 2

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert isinstance(manifest, dict)

    asset_filenames = {asset.filename for asset in store.assets}
    manifest_filenames = set(manifest.keys())

    assert manifest_filenames == asset_filenames

    for asset in store.assets:
        entry = manifest[asset.filename]
        assert isinstance(entry, dict)
        assert isinstance(entry.get("source_url"), str)
        assert entry["source_url"].strip()
        assert isinstance(entry.get("license"), str)
        assert entry["license"].strip()


def test_bundled_otter_facts_has_100_unique_facts_covering_all_species() -> None:
    store = LocalOtterFactStore(FACTS_PATH)
    assert store.count() == 100

    covered_species = {fact.species for fact in store.facts}
    missing = ALL_EXTANT_OTTER_SPECIES - covered_species
    assert not missing, f"Missing otter species in facts: {sorted(missing)}"
