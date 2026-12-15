"""Unit tests for the dev-only Wikimedia Commons otter asset fetcher script."""

import importlib.util
import io
import json
import sys
from pathlib import Path

import httpx
import pytest
from PIL import Image

from otter_bot.assets import SAFE_FILENAME_RE

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "fetch_otters.py"


def _load_fetch_otters_module():
    module_name = "otter_bot_test_fetch_otters"
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


fetch_otters_mod = _load_fetch_otters_module()


def _make_test_image_bytes(
    *,
    width: int = 1600,
    height: int = 1200,
    mode: str = "RGB",
    image_format: str = "PNG",
    noisy: bool = False,
) -> bytes:
    if noisy:
        import os

        channels = 4 if mode == "RGBA" else 3
        raw = os.urandom(width * height * channels)
        img = Image.frombytes(mode, (width, height), raw)
    else:
        color = (80, 140, 200, 128) if mode == "RGBA" else (80, 140, 200)
        img = Image.new(mode, (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format=image_format)
    return buf.getvalue()


def test_strip_html_removes_tags_and_decodes_entities() -> None:
    raw = '  <a href="https://example.com">Ada &amp; Grace</a>\n  <span>O&#39;Brien</span>  '
    assert fetch_otters_mod.strip_html(raw) == "Ada & Grace O'Brien"
    assert fetch_otters_mod.strip_html("") == ""


def test_sanitize_filename_normalizes_and_deduplicates() -> None:
    existing = {"cafe_otter_1.jpg"}
    first = fetch_otters_mod.sanitize_filename("File:Café Otter (1).png", existing)
    assert first == "cafe_otter_1_2.jpg"
    assert SAFE_FILENAME_RE.fullmatch(first)

    existing.add(first)
    second = fetch_otters_mod.sanitize_filename("File:Café Otter (1).webp", existing)
    assert second == "cafe_otter_1_3.jpg"
    assert SAFE_FILENAME_RE.fullmatch(second)

    fallback = fetch_otters_mod.sanitize_filename("File:!!!.jpg", set())
    assert fallback == "otter.jpg"
    assert SAFE_FILENAME_RE.fullmatch(fallback)


def test_process_image_resizes_flattens_rgba_and_enforces_byte_limit() -> None:
    rgba_png = _make_test_image_bytes(width=1600, height=1200, mode="RGBA", image_format="PNG")
    out = fetch_otters_mod.process_image(rgba_png, max_edge=1024, max_bytes=500_000)
    assert len(out) <= 500_000

    with Image.open(io.BytesIO(out)) as result:
        assert result.format == "JPEG"
        assert result.mode == "RGB"
        assert max(result.size) == 1024
        assert result.size == (1024, 768)

    noisy_png = _make_test_image_bytes(width=900, height=900, mode="RGB", noisy=True)
    tight_out = fetch_otters_mod.process_image(noisy_png, max_edge=1024, max_bytes=35_000)
    assert len(tight_out) <= 35_000


def test_fetch_category_candidates_filters_mime_license_and_missing_cc_by_author() -> None:
    api_payload = {
        "query": {
            "pages": [
                {
                    "title": "File:Valid_CC_BY.jpg",
                    "imageinfo": [
                        {
                            "mime": "image/jpeg",
                            "thumburl": "https://upload.wikimedia.org/valid_cc_by.jpg",
                            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Valid_CC_BY.jpg",
                            "extmetadata": {
                                "LicenseShortName": {"value": "CC BY 4.0"},
                                "Artist": {"value": '<a href="#">Jane Doe</a>'},
                            },
                        }
                    ],
                },
                {
                    "title": "File:Missing_Author_CC_BY.jpg",
                    "imageinfo": [
                        {
                            "mime": "image/jpeg",
                            "thumburl": "https://upload.wikimedia.org/no_author.jpg",
                            "descriptionurl": "https://commons.wikimedia.org/wiki/File:No_Author.jpg",
                            "extmetadata": {
                                "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                "Artist": {"value": "   <span></span>  "},
                            },
                        }
                    ],
                },
                {
                    "title": "File:Disallowed_License.jpg",
                    "imageinfo": [
                        {
                            "mime": "image/jpeg",
                            "thumburl": "https://upload.wikimedia.org/nonfree.jpg",
                            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Nonfree.jpg",
                            "extmetadata": {
                                "LicenseShortName": {"value": "CC BY-NC 4.0"},
                                "Artist": {"value": "Someone"},
                            },
                        }
                    ],
                },
                {
                    "title": "File:Wrong_Mime.svg",
                    "imageinfo": [
                        {
                            "mime": "image/svg+xml",
                            "url": "https://upload.wikimedia.org/vector.svg",
                            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Vector.svg",
                            "extmetadata": {
                                "LicenseShortName": {"value": "CC0"},
                                "Artist": {"value": ""},
                            },
                        }
                    ],
                },
            ]
        }
    }

    transport = httpx.MockTransport(lambda req: httpx.Response(200, json=api_payload))
    with httpx.Client(transport=transport) as client:
        candidates = fetch_otters_mod.fetch_category_candidates(client, "Category:Enhydra lutris")

    assert len(candidates) == 1
    assert candidates[0] == {
        "title": "File:Valid_CC_BY.jpg",
        "download_url": "https://upload.wikimedia.org/valid_cc_by.jpg",
        "source_url": "https://commons.wikimedia.org/wiki/File:Valid_CC_BY.jpg",
        "author": "Jane Doe",
        "license": "CC BY 4.0",
    }


def test_fetch_otters_end_to_end_sends_user_agent_and_writes_manifest(tmp_path: Path) -> None:
    sample_png = _make_test_image_bytes(width=640, height=480, mode="RGB", image_format="PNG")
    seen_user_agents: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_user_agents.append(request.headers.get("user-agent"))
        if request.url.host == "commons.wikimedia.org":
            category = request.url.params.get("gcmtitle", "")
            if category == "Category:Enhydra lutris":
                return httpx.Response(
                    200,
                    json={
                        "query": {
                            "pages": [
                                {
                                    "title": "File:Sea Otter Hero!.png",
                                    "imageinfo": [
                                        {
                                            "mime": "image/png",
                                            "thumburl": "https://upload.wikimedia.org/sea_otter.png",
                                            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Sea_Otter_Hero.png",
                                            "extmetadata": {
                                                "LicenseShortName": {"value": "CC BY 4.0"},
                                                "Artist": {"value": "<i>Ada Lovelace</i>"},
                                            },
                                        }
                                    ],
                                }
                            ]
                        }
                    },
                )
            return httpx.Response(200, json={"query": {"pages": []}})
        if request.url.host == "upload.wikimedia.org":
            return httpx.Response(200, content=sample_png)
        return httpx.Response(404)

    output_dir = tmp_path / "otters"
    manifest_path = tmp_path / "manifest.json"
    transport = httpx.MockTransport(handler)
    with httpx.Client(
        transport=transport,
        headers={"User-Agent": fetch_otters_mod.USER_AGENT},
    ) as client:
        downloaded = fetch_otters_mod.fetch_otters(
            count=5,
            output_dir=output_dir,
            manifest_path=manifest_path,
            client=client,
            delay_seconds=0.0,
        )

    assert downloaded == 1
    assert all(ua == fetch_otters_mod.USER_AGENT for ua in seen_user_agents)
    saved_files = list(output_dir.iterdir())
    assert [p.name for p in saved_files] == ["sea_otter_hero.jpg"]
    assert saved_files[0].stat().st_size <= fetch_otters_mod.MAX_FILE_SIZE_BYTES

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest == {
        "sea_otter_hero.jpg": {
            "author": "Ada Lovelace",
            "license": "CC BY 4.0",
            "source_url": "https://commons.wikimedia.org/wiki/File:Sea_Otter_Hero.png",
        }
    }


def test_cli_prune_manifest_removes_orphans_without_network(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output_dir = tmp_path / "otters"
    output_dir.mkdir()
    (output_dir / "keep_me.jpg").write_bytes(b"img")

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "keep_me.jpg": {
                    "author": "Jane",
                    "license": "CC0",
                    "source_url": "https://commons.wikimedia.org/wiki/File:Keep.jpg",
                },
                "deleted_otter.jpg": {
                    "author": "Jane",
                    "license": "CC0",
                    "source_url": "https://commons.wikimedia.org/wiki/File:Deleted.jpg",
                },
            }
        ),
        encoding="utf-8",
    )

    def fail_on_http(*args, **kwargs):
        raise AssertionError("HTTP client should not be called during --prune-manifest")

    monkeypatch.setattr(fetch_otters_mod.httpx, "Client", fail_on_http)

    rejected_path = tmp_path / "rejected.json"
    cli_args = [
        "--prune-manifest",
        "--output-dir",
        str(output_dir),
        "--manifest",
        str(manifest_path),
        "--rejected",
        str(rejected_path),
    ]
    exit_code = fetch_otters_mod.main(cli_args)

    assert exit_code == 0
    pruned = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert list(pruned.keys()) == ["keep_me.jpg"]
    rejected = json.loads(rejected_path.read_text(encoding="utf-8"))
    assert rejected == ["https://commons.wikimedia.org/wiki/File:Deleted.jpg"]

    assert fetch_otters_mod.main(cli_args) == 0
    assert json.loads(rejected_path.read_text(encoding="utf-8")) == [
        "https://commons.wikimedia.org/wiki/File:Deleted.jpg"
    ]


def test_fetch_otters_skips_rejected_source_urls(tmp_path: Path) -> None:
    sample_png = _make_test_image_bytes(width=640, height=480, mode="RGB", image_format="PNG")
    downloaded_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "commons.wikimedia.org":
            if request.url.params.get("gcmtitle") == "Category:Enhydra lutris":
                return httpx.Response(
                    200,
                    json={
                        "query": {
                            "pages": [
                                {
                                    "title": "File:Rejected_Otter.png",
                                    "imageinfo": [
                                        {
                                            "mime": "image/png",
                                            "thumburl": "https://upload.wikimedia.org/rejected.png",
                                            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Rejected.png",
                                            "extmetadata": {
                                                "LicenseShortName": {"value": "CC0"},
                                                "Artist": {"value": "Someone"},
                                            },
                                        }
                                    ],
                                },
                                {
                                    "title": "File:Fresh_Otter.png",
                                    "imageinfo": [
                                        {
                                            "mime": "image/png",
                                            "thumburl": "https://upload.wikimedia.org/fresh.png",
                                            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Fresh.png",
                                            "extmetadata": {
                                                "LicenseShortName": {"value": "CC0"},
                                                "Artist": {"value": "Someone"},
                                            },
                                        }
                                    ],
                                },
                            ]
                        }
                    },
                )
            return httpx.Response(200, json={"query": {"pages": []}})
        if request.url.host == "upload.wikimedia.org":
            downloaded_urls.append(str(request.url))
            return httpx.Response(200, content=sample_png)
        return httpx.Response(404)

    output_dir = tmp_path / "otters"
    manifest_path = tmp_path / "manifest.json"
    rejected_path = tmp_path / "rejected.json"
    rejected_path.write_text(
        json.dumps(["https://commons.wikimedia.org/wiki/File:Rejected.png"]),
        encoding="utf-8",
    )

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        downloaded = fetch_otters_mod.fetch_otters(
            count=5,
            output_dir=output_dir,
            manifest_path=manifest_path,
            rejected_path=rejected_path,
            client=client,
            delay_seconds=0.0,
        )

    assert downloaded == 1
    assert downloaded_urls == ["https://upload.wikimedia.org/fresh.png"]
    assert [p.name for p in output_dir.iterdir()] == ["fresh_otter.jpg"]
