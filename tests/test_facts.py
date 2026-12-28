"""Unit tests for LocalOtterFactStore validation and non-repeating selection."""

import itertools
import json
import random
from pathlib import Path

import pytest

from otter_bot.facts import LocalOtterFactStore, OtterFact


def _write_facts(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_store_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        LocalOtterFactStore(tmp_path / "missing.json")


def test_store_rejects_invalid_json(tmp_path: Path) -> None:
    bad_file = tmp_path / "bad.json"
    bad_file.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid facts JSON"):
        LocalOtterFactStore(bad_file)


@pytest.mark.parametrize("payload", [{}, [], "not-a-list"])
def test_store_rejects_non_array_or_empty_payload(tmp_path: Path, payload: object) -> None:
    facts_file = _write_facts(tmp_path / "facts.json", payload)
    with pytest.raises(ValueError, match="non-empty JSON array"):
        LocalOtterFactStore(facts_file)


def test_store_rejects_non_object_entry(tmp_path: Path) -> None:
    facts_file = _write_facts(tmp_path / "facts.json", ["plain string"])
    with pytest.raises(ValueError, match="index 0 must be a JSON object"):
        LocalOtterFactStore(facts_file)


@pytest.mark.parametrize("missing_field", ["species", "scientific_name", "fact"])
def test_store_rejects_missing_or_blank_required_field(tmp_path: Path, missing_field: str) -> None:
    entry = {
        "species": "Sea Otter",
        "scientific_name": "Enhydra lutris",
        "fact": "Sea otters use rocks as tools.",
    }
    entry[missing_field] = "   "
    facts_file = _write_facts(tmp_path / "facts.json", [entry])
    with pytest.raises(ValueError, match=f"non-empty string '{missing_field}'"):
        LocalOtterFactStore(facts_file)


def test_store_rejects_duplicate_facts_case_insensitively(tmp_path: Path) -> None:
    facts_file = _write_facts(
        tmp_path / "facts.json",
        [
            {
                "species": "Sea Otter",
                "scientific_name": "Enhydra lutris",
                "fact": "Sea otters have dense fur.",
            },
            {
                "species": "Sea Otter",
                "scientific_name": "Enhydra lutris",
                "fact": "  sea otters have dense fur. ",
            },
        ],
    )
    with pytest.raises(ValueError, match="Duplicate fact entry at index 1"):
        LocalOtterFactStore(facts_file)


def test_pick_random_handles_single_fact(tmp_path: Path) -> None:
    facts_file = _write_facts(
        tmp_path / "facts.json",
        [
            {
                "species": "Sea Otter",
                "scientific_name": "Enhydra lutris",
                "fact": "Only one fact.",
            }
        ],
    )
    store = LocalOtterFactStore(facts_file, rng=random.Random(1))
    assert store.count() == 1
    assert store.pick_random() == OtterFact(
        species="Sea Otter",
        scientific_name="Enhydra lutris",
        fact="Only one fact.",
    )
    assert store.pick_random().fact == "Only one fact."


def test_pick_random_avoids_immediate_repeats_across_reshuffles(tmp_path: Path) -> None:
    facts_file = _write_facts(
        tmp_path / "facts.json",
        [
            {
                "species": "Sea Otter",
                "scientific_name": "Enhydra lutris",
                "fact": "Fact one.",
            },
            {
                "species": "Giant Otter",
                "scientific_name": "Pteronura brasiliensis",
                "fact": "Fact two.",
            },
        ],
    )
    store = LocalOtterFactStore(facts_file, rng=random.Random(42))
    assert store.count() == 2

    draws = [store.pick_random().fact for _ in range(30)]
    for prev, curr in itertools.pairwise(draws):
        assert prev != curr
