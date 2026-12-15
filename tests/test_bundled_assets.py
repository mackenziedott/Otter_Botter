"""Validation tests for the committed bundled otter images and manifest."""

import json
from pathlib import Path

from otter_bot.assets import LocalOtterAssetStore

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets" / "otters"
MANIFEST_PATH = REPO_ROOT / "assets" / "manifest.json"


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
