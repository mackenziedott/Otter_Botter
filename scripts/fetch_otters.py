"""Dev-only CLI to fetch, resize, optimize, and prune bundled otter images."""

import argparse
import contextlib
import io
import itertools
import json
import logging
import re
import sys
import time
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

import httpx
from PIL import Image, ImageOps

WIKIMEDIA_API_URL = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = "OtterBotAssetFetcher/0.1 (https://github.com/Otter_Botter)"
CATEGORIES = (
    "Category:Enhydra lutris",
    "Category:Lontra canadensis",
    "Category:Aonyx cinereus",
)
ALLOWED_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
ALLOWED_LICENSES = frozenset(
    {
        "CC0",
        "Public domain",
        "CC BY 2.0",
        "CC BY 3.0",
        "CC BY 4.0",
        "CC BY-SA 2.0",
        "CC BY-SA 3.0",
        "CC BY-SA 4.0",
    }
)
MAX_EDGE_PX = 1024
MAX_FILE_SIZE_BYTES = 500_000
MAX_FILE_COUNT = 100
MAX_TOTAL_SIZE_BYTES = 25_000_000
QUALITY_STEPS = (85, 75, 65, 60)
DEFAULT_REJECTED_PATH = Path("scripts/rejected_otters.json")

logger = logging.getLogger(__name__)


class _TextExtractor(HTMLParser):
    """Extract plain text from HTML fragments while unescaping entities."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"br", "p", "div", "li", "td", "tr"}:
            self._chunks.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"br", "p", "div", "li", "td", "tr"}:
            self._chunks.append(" ")

    def handle_data(self, data: str) -> None:
        self._chunks.append(data)

    def get_text(self) -> str:
        return " ".join("".join(self._chunks).split())


def strip_html(raw_html: str) -> str:
    """Strip HTML tags, decode entities, and collapse whitespace."""
    if not raw_html:
        return ""
    extractor = _TextExtractor()
    extractor.feed(raw_html)
    extractor.close()
    return extractor.get_text()


def requires_attribution(license_name: str) -> bool:
    """Return True if the license requires author attribution."""
    normalized = license_name.strip().upper().replace("-", " ")
    return normalized.startswith("CC BY")


def sanitize_filename(title: str, existing: set[str]) -> str:
    """Convert a Wikimedia File title into a unique ASCII JPEG filename."""
    cleaned = re.sub(r"^file:", "", title.strip(), flags=re.IGNORECASE)
    stem = Path(cleaned).stem if Path(cleaned).suffix else cleaned
    ascii_stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9_-]+", "_", ascii_stem.lower()).strip("_-")
    base = slug[:64].rstrip("_-") or "otter"

    candidate = f"{base}.jpg"
    if candidate not in existing:
        return candidate

    suffix_num = 2
    while True:
        trimmed = base[:56].rstrip("_-") or "otter"
        candidate = f"{trimmed}_{suffix_num}.jpg"
        if candidate not in existing:
            return candidate
        suffix_num += 1


def _to_rgb(img: Image.Image) -> Image.Image:
    """Flatten alpha channels onto white and convert image to RGB."""
    if img.mode in {"RGBA", "LA", "PA"} or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def _encode_jpeg(img: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def process_image(
    raw_bytes: bytes,
    max_edge: int = MAX_EDGE_PX,
    max_bytes: int = MAX_FILE_SIZE_BYTES,
) -> bytes:
    """Transpose EXIF, resize to <= max_edge, convert to RGB JPEG, and fit under max_bytes."""
    with Image.open(io.BytesIO(raw_bytes)) as opened:
        transposed = ImageOps.exif_transpose(opened)
        rgb = _to_rgb(transposed)

    if max(rgb.size) > max_edge:
        rgb.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)

    for quality in QUALITY_STEPS:
        data = _encode_jpeg(rgb, quality=quality)
        if len(data) <= max_bytes:
            return data

    current = rgb
    lowest_quality = QUALITY_STEPS[-1]
    while True:
        new_width = int(current.width * 0.85)
        new_height = int(current.height * 0.85)
        if new_width < 64 or new_height < 64:
            break
        current = current.resize((new_width, new_height), Image.Resampling.LANCZOS)
        data = _encode_jpeg(current, quality=lowest_quality)
        if len(data) <= max_bytes:
            return data

    raise ValueError(f"Could not compress image under {max_bytes} bytes")


def _load_manifest(manifest_path: Path) -> dict[str, dict[str, str]]:
    if not manifest_path.exists():
        return {}
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Manifest at {manifest_path} must be a JSON object")
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, dict)}


def _save_manifest(manifest_path: Path, manifest: dict[str, dict[str, str]]) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _load_rejected(rejected_path: Path) -> set[str]:
    if not rejected_path.exists():
        return set()
    raw = json.loads(rejected_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"Rejected URLs file at {rejected_path} must be a JSON list")
    return {item.strip() for item in raw if isinstance(item, str) and item.strip()}


def _save_rejected(rejected_path: Path, rejected_urls: set[str]) -> None:
    rejected_path.parent.mkdir(parents=True, exist_ok=True)
    rejected_path.write_text(
        json.dumps(sorted(rejected_urls), indent=2) + "\n",
        encoding="utf-8",
    )


def prune_manifest(
    output_dir: Path,
    manifest_path: Path,
    rejected_path: Path | None = None,
) -> tuple[int, int, int]:
    """Remove orphaned manifest entries and record their source URLs as rejected."""
    rejected_urls = _load_rejected(rejected_path) if rejected_path is not None else set()
    if not manifest_path.exists():
        return (0, 0, len(rejected_urls))

    manifest = _load_manifest(manifest_path)
    kept: dict[str, dict[str, str]] = {}
    for filename, meta in manifest.items():
        if (output_dir / filename).is_file():
            kept[filename] = meta
        else:
            source_url = meta.get("source_url")
            if isinstance(source_url, str) and source_url.strip():
                rejected_urls.add(source_url.strip())

    removed_count = len(manifest) - len(kept)
    _save_manifest(manifest_path, kept)
    if rejected_path is not None:
        _save_rejected(rejected_path, rejected_urls)
    return (removed_count, len(kept), len(rejected_urls))


def fetch_category_candidates(
    client: httpx.Client,
    category: str,
    limit: int = 50,
    skip_source_urls: set[str] | None = None,
) -> list[dict[str, str]]:
    """Query Wikimedia Commons for openly licensed photographic files in a category."""
    candidates: list[dict[str, str]] = []
    gcmcontinue: str | None = None
    seen_tokens: set[str] = set()
    skip_urls = skip_source_urls or set()

    while len(candidates) < limit:
        params: dict[str, str | int] = {
            "action": "query",
            "generator": "categorymembers",
            "gcmtitle": category,
            "gcmtype": "file",
            "gcmlimit": min(limit, 50),
            "prop": "imageinfo",
            "iiprop": "url|mime|extmetadata",
            "iiurlwidth": 1280,
            "format": "json",
            "formatversion": 2,
        }
        if gcmcontinue is not None:
            params["gcmcontinue"] = gcmcontinue

        response = client.get(WIKIMEDIA_API_URL, params=params)
        response.raise_for_status()
        payload = response.json()

        pages = payload.get("query", {}).get("pages", [])
        for page in pages:
            title = str(page.get("title", ""))
            imageinfo_list = page.get("imageinfo") or []
            if not imageinfo_list:
                continue
            info = imageinfo_list[0]
            mime = str(info.get("mime", ""))
            if mime not in ALLOWED_MIME_TYPES:
                continue

            extmeta = info.get("extmetadata") or {}
            license_name = str(extmeta.get("LicenseShortName", {}).get("value", "")).strip()
            if license_name not in ALLOWED_LICENSES:
                continue

            raw_artist = str(extmeta.get("Artist", {}).get("value", ""))
            author = strip_html(raw_artist)
            if requires_attribution(license_name) and not author:
                continue

            download_url = str(info.get("thumburl") or info.get("url") or "").strip()
            source_url = str(info.get("descriptionurl") or info.get("url") or "").strip()
            if not download_url or not source_url or source_url in skip_urls:
                continue

            candidates.append(
                {
                    "title": title,
                    "download_url": download_url,
                    "source_url": source_url,
                    "author": author,
                    "license": license_name,
                }
            )
            if len(candidates) >= limit:
                break

        next_token = payload.get("continue", {}).get("gcmcontinue")
        if not next_token:
            break
        token_str = str(next_token)
        if token_str in seen_tokens:
            break
        seen_tokens.add(token_str)
        gcmcontinue = token_str

    return candidates


def fetch_otters(
    count: int,
    output_dir: Path,
    manifest_path: Path,
    rejected_path: Path | None = None,
    client: httpx.Client | None = None,
    delay_seconds: float = 0.3,
) -> int:
    """Download, optimize, and record up to `count` otter photos from Wikimedia Commons."""
    if count <= 0:
        raise ValueError("count must be a positive integer")

    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = _load_manifest(manifest_path)
    rejected_urls = _load_rejected(rejected_path) if rejected_path is not None else set()

    existing_files = [
        path for path in output_dir.iterdir() if path.is_file() and not path.name.startswith(".")
    ]
    existing_names = {path.name for path in existing_files}
    existing_count = len(existing_files)
    existing_total_bytes = sum(path.stat().st_size for path in existing_files)
    known_source_urls = {
        meta["source_url"]
        for meta in manifest.values()
        if isinstance(meta.get("source_url"), str) and meta["source_url"]
    }
    skip_urls = known_source_urls | rejected_urls

    client_cm = (
        contextlib.nullcontext(client)
        if client is not None
        else httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=30.0)
    )

    downloaded = 0
    try:
        with client_cm as active_client:
            category_lists = [
                fetch_category_candidates(
                    active_client,
                    category,
                    limit=max(count, 25),
                    skip_source_urls=skip_urls,
                )
                for category in CATEGORIES
            ]
            interleaved = [
                item
                for group in itertools.zip_longest(*category_lists)
                for item in group
                if item is not None
            ]

            for candidate in interleaved:
                if downloaded >= count:
                    break
                if candidate["source_url"] in skip_urls:
                    continue

                if delay_seconds > 0:
                    time.sleep(delay_seconds)

                try:
                    img_response = active_client.get(candidate["download_url"])
                    img_response.raise_for_status()
                    jpeg_bytes = process_image(img_response.content)
                except (httpx.HTTPError, OSError, ValueError) as exc:
                    logger.warning("Skipping %s: %s", candidate["title"], exc)
                    continue

                filename = sanitize_filename(candidate["title"], existing_names)
                (output_dir / filename).write_bytes(jpeg_bytes)

                existing_names.add(filename)
                skip_urls.add(candidate["source_url"])
                existing_count += 1
                existing_total_bytes += len(jpeg_bytes)
                manifest[filename] = {
                    "source_url": candidate["source_url"],
                    "author": candidate["author"],
                    "license": candidate["license"],
                }
                downloaded += 1
                logger.info("Saved %s (%d bytes)", filename, len(jpeg_bytes))
    finally:
        _save_manifest(manifest_path, manifest)

    if existing_count > MAX_FILE_COUNT or existing_total_bytes > MAX_TOTAL_SIZE_BYTES:
        logger.warning(
            "Staged %d file(s) (%d bytes), which exceeds current runtime limits "
            "(%d files / %d bytes); prune or adjust limits before committing.",
            existing_count,
            existing_total_bytes,
            MAX_FILE_COUNT,
            MAX_TOTAL_SIZE_BYTES,
        )

    return downloaded


def _positive_int(raw_value: str) -> int:
    value = int(raw_value)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return value


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for fetch_otters.py."""
    parser = argparse.ArgumentParser(description="Fetch and optimize bundled otter photos.")
    parser.add_argument(
        "--count",
        type=_positive_int,
        default=20,
        help="Maximum number of new otter images to download (default: 20)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("assets/otters"),
        help="Target directory for bundled otter images (default: assets/otters)",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("assets/manifest.json"),
        help="Path to manifest JSON file (default: assets/manifest.json)",
    )
    parser.add_argument(
        "--rejected",
        type=Path,
        default=DEFAULT_REJECTED_PATH,
        help=(
            "Path to JSON list of rejected source URLs so deleted photos are skipped on "
            "future grabs (default: scripts/rejected_otters.json)"
        ),
    )
    parser.add_argument(
        "--prune-manifest",
        action="store_true",
        help="Remove manifest entries missing from --output-dir and record them in --rejected",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run asset fetching or manifest pruning."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)

    if args.prune_manifest:
        removed, remaining, rejected_total = prune_manifest(
            args.output_dir,
            args.manifest,
            rejected_path=args.rejected,
        )
        logger.info(
            "Pruned %d orphaned manifest entries (%d remaining, %d total rejected URLs)",
            removed,
            remaining,
            rejected_total,
        )
        return 0

    downloaded = fetch_otters(
        count=args.count,
        output_dir=args.output_dir,
        manifest_path=args.manifest,
        rejected_path=args.rejected,
    )
    logger.info("Downloaded %d new otter image(s)", downloaded)
    return 0


if __name__ == "__main__":
    sys.exit(main())
