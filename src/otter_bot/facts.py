"""Bundled otter facts validation and non-repeating random selection."""

import json
import random
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class OtterFact:
    """Validated bundled otter fact with species metadata."""

    species: str
    scientific_name: str
    fact: str


def _parse_facts(facts_path: Path) -> tuple[OtterFact, ...]:
    if not facts_path.exists() or not facts_path.is_file():
        raise ValueError(f"Facts file does not exist: {facts_path}")

    try:
        raw = json.loads(facts_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid facts JSON at {facts_path}: {exc}") from exc

    if not isinstance(raw, list) or not raw:
        raise ValueError(f"Facts file at {facts_path} must be a non-empty JSON array")

    facts: list[OtterFact] = []
    seen_facts: set[str] = set()

    for idx, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise ValueError(f"Fact entry at index {idx} must be a JSON object")

        parsed: dict[str, str] = {}
        for field in ("species", "scientific_name", "fact"):
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Fact entry at index {idx} requires a non-empty string '{field}'")
            parsed[field] = value.strip()

        normalized_fact = parsed["fact"].casefold()
        if normalized_fact in seen_facts:
            raise ValueError(f"Duplicate fact entry at index {idx}")
        seen_facts.add(normalized_fact)

        facts.append(
            OtterFact(
                species=parsed["species"],
                scientific_name=parsed["scientific_name"],
                fact=parsed["fact"],
            )
        )

    return tuple(facts)


class LocalOtterFactStore:
    """Validates and serves bundled otter facts from a local JSON file."""

    def __init__(
        self,
        facts_path: Path,
        rng: random.Random | None = None,
    ) -> None:
        self._facts_path = facts_path
        self._rng = rng if rng is not None else random.Random()
        self._facts: tuple[OtterFact, ...] = _parse_facts(facts_path)
        self._bag: list[OtterFact] = []
        self._last_fact: OtterFact | None = None

    @property
    def facts(self) -> tuple[OtterFact, ...]:
        """Return all validated otter facts."""
        return self._facts

    def count(self) -> int:
        """Return the number of validated otter facts."""
        return len(self._facts)

    def pick_random(self) -> OtterFact:
        """Pick an otter fact without immediate back-to-back repeats when count >= 2."""
        if len(self._facts) == 1:
            chosen = self._facts[0]
            self._last_fact = chosen
            return chosen

        if not self._bag:
            self._bag = list(self._facts)
            self._rng.shuffle(self._bag)
            if self._last_fact is not None and self._bag[-1] == self._last_fact:
                self._bag[-1], self._bag[-2] = self._bag[-2], self._bag[-1]

        chosen = self._bag.pop()
        self._last_fact = chosen
        return chosen
