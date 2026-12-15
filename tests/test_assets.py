"""Unit tests for LocalOtterAssetStore validation and selection."""

import itertools
import json
import random
from pathlib import Path

import pytest

from otter_bot.assets import (
    MAX_FILE_COUNT,
    MAX_FILE_SIZE_BYTES,
    LocalOtterAssetStore,
)


def test_rejects_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        LocalOtterAssetStore(tmp_path / "missing")


def test_rejects_empty_directory(tmp_path: Path) -> None:
    empty_dir = tmp_path / "otters"
    empty_dir.mkdir()
    with pytest.raises(ValueError, match="empty"):
        LocalOtterAssetStore(empty_dir)


def test_rejects_hidden_dotfile(tmp_path: Path, create_image) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, "otter1.png")
    (assets_dir / ".DS_Store").write_bytes(b"meta")

    with pytest.raises(ValueError, match="Hidden dotfile"):
        LocalOtterAssetStore(assets_dir)


def test_rejects_subdirectory(tmp_path: Path, create_image) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, "otter1.png")
    (assets_dir / "nested").mkdir()

    with pytest.raises(ValueError, match="Subdirectory"):
        LocalOtterAssetStore(assets_dir)


def test_rejects_unsupported_extension(tmp_path: Path, create_image) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, "otter1.png")
    (assets_dir / "notes.txt").write_text("not an image", encoding="utf-8")

    with pytest.raises(ValueError, match="Unsupported image extension"):
        LocalOtterAssetStore(assets_dir)


@pytest.mark.parametrize(
    "bad_filename",
    ["cute otter (1).jpg", "otter space.png", "ötteŕ.jpg"],
)
def test_rejects_unsafe_filename_characters(
    tmp_path: Path, create_image, bad_filename: str
) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, bad_filename)

    with pytest.raises(ValueError, match="unsupported characters"):
        LocalOtterAssetStore(assets_dir)


def test_rejects_symlink(tmp_path: Path, create_image, monkeypatch: pytest.MonkeyPatch) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, "link_otter.png")

    orig_is_symlink = Path.is_symlink

    def fake_is_symlink(self: Path) -> bool:
        if self.name == "link_otter.png":
            return True
        return orig_is_symlink(self)

    monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)

    with pytest.raises(ValueError, match="Symlink"):
        LocalOtterAssetStore(assets_dir)


def test_rejects_zero_byte_file(tmp_path: Path, create_image) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, "empty.jpg", size_bytes=0)

    with pytest.raises(ValueError, match="0-byte"):
        LocalOtterAssetStore(assets_dir)


def test_rejects_oversized_file(tmp_path: Path, create_image) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, "huge.jpg", size_bytes=MAX_FILE_SIZE_BYTES + 1)

    with pytest.raises(ValueError, match=str(MAX_FILE_SIZE_BYTES)):
        LocalOtterAssetStore(assets_dir)


def test_rejects_too_many_files(tmp_path: Path, create_image) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    for i in range(MAX_FILE_COUNT + 1):
        create_image(assets_dir, f"otter_{i:03d}.png")

    with pytest.raises(ValueError, match=str(MAX_FILE_COUNT)):
        LocalOtterAssetStore(assets_dir)


def test_rejects_total_size_over_limit(
    tmp_path: Path, create_image, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("otter_bot.assets.MAX_TOTAL_SIZE_BYTES", 1000)
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, "a.jpg", size_bytes=600)
    create_image(assets_dir, "b.jpg", size_bytes=600)

    with pytest.raises(ValueError, match="total limit"):
        LocalOtterAssetStore(assets_dir)


def test_loads_manifest_metadata_and_rejects_malformed_json(tmp_path: Path, create_image) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, "sea_otter.jpg")

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "sea_otter.jpg": {
                    "author": "Jane Doe",
                    "license": "CC BY 4.0",
                    "source_url": "https://commons.wikimedia.org/wiki/File:Sea_otter.jpg",
                }
            }
        ),
        encoding="utf-8",
    )

    store = LocalOtterAssetStore(assets_dir, manifest_path=manifest_path)
    assert store.count() == 1
    asset = store.assets[0]
    assert asset.author == "Jane Doe"
    assert asset.license == "CC BY 4.0"
    assert asset.source_url == "https://commons.wikimedia.org/wiki/File:Sea_otter.jpg"

    manifest_path.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid manifest JSON"):
        LocalOtterAssetStore(assets_dir, manifest_path=manifest_path)


def test_rejects_cc_by_entry_without_author(tmp_path: Path, create_image) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, "sea_otter.jpg")

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps({"sea_otter.jpg": {"license": "CC BY-SA 4.0", "author": ""}}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="requires a non-empty 'author'"):
        LocalOtterAssetStore(assets_dir, manifest_path=manifest_path)


def test_pick_random_single_image_returns_sole_asset(tmp_path: Path, create_image) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, "only_otter.png")

    store = LocalOtterAssetStore(assets_dir, rng=random.Random(0))
    assert store.pick_random().filename == "only_otter.png"
    assert store.pick_random().filename == "only_otter.png"


def test_pick_random_never_repeats_back_to_back_across_reshuffles(
    tmp_path: Path, create_image
) -> None:
    assets_dir = tmp_path / "otters"
    assets_dir.mkdir()
    create_image(assets_dir, "a.png")
    create_image(assets_dir, "b.png")
    create_image(assets_dir, "c.png")

    store = LocalOtterAssetStore(assets_dir, rng=random.Random(42))
    draws = [store.pick_random().filename for _ in range(30)]

    assert set(draws) == {"a.png", "b.png", "c.png"}
    for prev, curr in itertools.pairwise(draws):
        assert prev != curr
