"""Bundled otter image validation and non-repeating random selection."""

import json
import random
import re
from dataclasses import dataclass
from pathlib import Path

ALLOWED_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9_-]+\.(?:png|jpg|jpeg|webp|gif)$", re.IGNORECASE)
MAX_FILE_SIZE_BYTES = 500_000
MAX_TOTAL_SIZE_BYTES = 25_000_000
MAX_FILE_COUNT = 100


@dataclass(frozen=True, slots=True)
class OtterAsset:
    """Validated bundled otter image and optional attribution metadata."""

    path: Path
    filename: str
    size_bytes: int
    author: str | None = None
    license: str | None = None
    source_url: str | None = None


def _requires_attribution(license_name: str | None) -> bool:
    if not license_name:
        return False
    normalized = license_name.strip().upper().replace("-", " ")
    return normalized.startswith("CC BY")


def _load_manifest(manifest_path: Path | None) -> dict[str, dict[str, str]]:
    if manifest_path is None or not manifest_path.exists():
        return {}
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid manifest JSON at {manifest_path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ValueError(f"Manifest at {manifest_path} must be a JSON object keyed by filename")

    manifest: dict[str, dict[str, str]] = {}
    for filename, entry in raw.items():
        if not isinstance(filename, str) or not isinstance(entry, dict):
            raise ValueError(f"Manifest entry for {filename!r} must be a JSON object")
        parsed_entry: dict[str, str] = {}
        for field in ("source_url", "author", "license"):
            value = entry.get(field)
            if value is not None:
                if not isinstance(value, str):
                    raise ValueError(f"Manifest field '{field}' for {filename!r} must be a string")
                stripped = value.strip()
                if stripped:
                    parsed_entry[field] = stripped
        if _requires_attribution(parsed_entry.get("license")) and not parsed_entry.get("author"):
            raise ValueError(
                f"Manifest entry for {filename!r} requires a non-empty 'author' for "
                f"license {parsed_entry.get('license')!r}"
            )
        manifest[filename] = parsed_entry
    return manifest


class LocalOtterAssetStore:
    """Validates and serves bundled otter images from a local directory."""

    def __init__(
        self,
        assets_dir: Path,
        manifest_path: Path | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._assets_dir = assets_dir
        self._manifest_path = manifest_path
        self._rng = rng if rng is not None else random.Random()
        self._assets: tuple[OtterAsset, ...] = self._scan_and_validate()
        self._bag: list[OtterAsset] = []
        self._last_filename: str | None = None

    def _scan_and_validate(self) -> tuple[OtterAsset, ...]:
        if not self._assets_dir.exists() or not self._assets_dir.is_dir():
            raise ValueError(f"Assets directory does not exist: {self._assets_dir}")

        manifest = _load_manifest(self._manifest_path)
        entries = sorted(self._assets_dir.iterdir(), key=lambda p: p.name)
        if not entries:
            raise ValueError(f"Assets directory is empty: {self._assets_dir}")

        assets: list[OtterAsset] = []
        total_bytes = 0

        for entry in entries:
            if entry.name.startswith("."):
                raise ValueError(f"Hidden dotfile not allowed in assets directory: {entry.name}")
            if entry.is_symlink():
                raise ValueError(f"Symlink not allowed in assets directory: {entry.name}")
            if entry.is_dir():
                raise ValueError(f"Subdirectory not allowed in assets directory: {entry.name}")
            if entry.suffix.lower() not in ALLOWED_EXTENSIONS:
                raise ValueError(f"Unsupported image extension in assets directory: {entry.name}")
            if not SAFE_FILENAME_RE.fullmatch(entry.name):
                raise ValueError(
                    f"Filename contains unsupported characters for Discord attachment URLs: "
                    f"{entry.name}"
                )

            size_bytes = entry.stat().st_size
            if size_bytes <= 0:
                raise ValueError(f"Empty (0-byte) image file not allowed: {entry.name}")
            if size_bytes > MAX_FILE_SIZE_BYTES:
                raise ValueError(
                    f"Image {entry.name} exceeds {MAX_FILE_SIZE_BYTES} byte limit "
                    f"({size_bytes} bytes)"
                )

            total_bytes += size_bytes
            meta = manifest.get(entry.name, {})
            assets.append(
                OtterAsset(
                    path=entry,
                    filename=entry.name,
                    size_bytes=size_bytes,
                    author=meta.get("author"),
                    license=meta.get("license"),
                    source_url=meta.get("source_url"),
                )
            )

        if len(assets) > MAX_FILE_COUNT:
            raise ValueError(
                f"Assets directory exceeds {MAX_FILE_COUNT} file limit ({len(assets)} files)"
            )
        if total_bytes > MAX_TOTAL_SIZE_BYTES:
            raise ValueError(
                f"Assets directory exceeds {MAX_TOTAL_SIZE_BYTES} byte total limit "
                f"({total_bytes} bytes)"
            )

        return tuple(assets)

    @property
    def assets(self) -> tuple[OtterAsset, ...]:
        """Return all validated otter assets."""
        return self._assets

    def count(self) -> int:
        """Return the number of validated otter assets."""
        return len(self._assets)

    def pick_random(self) -> OtterAsset:
        """Pick an otter asset without immediate back-to-back repeats when count >= 2."""
        if len(self._assets) == 1:
            chosen = self._assets[0]
            self._last_filename = chosen.filename
            return chosen

        if not self._bag:
            self._bag = list(self._assets)
            self._rng.shuffle(self._bag)
            if self._last_filename is not None and self._bag[-1].filename == self._last_filename:
                self._bag[-1], self._bag[-2] = self._bag[-2], self._bag[-1]

        chosen = self._bag.pop()
        self._last_filename = chosen.filename
        return chosen
