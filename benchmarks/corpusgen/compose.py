"""Write text and record, at the same time, every fact the text states.

Every name, date, address or number that identifies someone goes through a :class:`Composer`, so
the ground truth can never drift from the file content. Corpora and phenomena share it.

A *bank* is the per-language table of a corpus TOML file. ``fill`` understands the slots
``{person} {person2} {org} {concept} {concept2} {date} {amount} {count} {wp}``; any other slot
must be passed as a keyword argument.
"""

from __future__ import annotations

import random
import re
from datetime import date, timedelta
from typing import Any

from benchmarks.corpusgen.model import (
    Concept,
    KnowledgeUnit,
    Mention,
    Organisation,
    Person,
    Pii,
    Unit,
    World,
)
from benchmarks.corpusgen.text import long_date, short_date

_SLOT = re.compile(r"\{(\w+)\}")


class Composer:
    def __init__(
        self,
        world: World,
        rng: random.Random,
        key: str,
        language: str,
        bank: dict[str, Any],
        day: str,
        people: list[Person] | None = None,
        concepts: list[Concept] | None = None,
    ) -> None:
        self.world = world
        self.rng = rng
        self.key = key
        self.language = language
        self.bank = bank
        self.day = day
        self.people = people or rng.sample(world.people, 5)
        self.concepts = concepts or rng.sample(world.concepts, 3)
        self._decks: dict[str, list[str]] = {}
        self._ku_count = 0

    # --- draws ----------------------------------------------------------------

    def draw(self, pool: str) -> str:
        """Draw from ``bank[pool]`` without replacement (reshuffled once exhausted)."""
        deck = self._decks.get(pool)
        if not deck:
            deck = list(self.bank[pool])
            self.rng.shuffle(deck)
            self._decks[pool] = deck
        return deck.pop()

    def near(self, spread: int = 60) -> str:
        offset = self.rng.randint(-spread, spread)
        return (date.fromisoformat(self.day) + timedelta(days=offset)).isoformat()

    def amount(self) -> str:
        low, high, step = self.bank.get("amount_range", (1200, 480_000, 50))
        grouped = f"{self.rng.randrange(low, high, step):,}"
        if self.language == "en":
            return f"{self.bank.get('currency', '€')}{grouped}"
        return grouped.replace(",", "." if self.language == "de" else " ") + " €"

    # --- recorded entities ----------------------------------------------------

    def person(self, unit: Unit, person: Person | None = None, full: bool = False) -> str:
        person = person or self.rng.choice(self.people)
        name, fr, en, initial = person.variants()[:4]
        if full:
            surface = name
        else:
            polite = en if self.language == "en" else fr
            if self.language == "de":
                polite = person.extra_variants[0]
            surface = self.rng.choices([name, polite, initial], weights=(6, 3, 1))[0]
        self._mention(unit, Mention(person.id, "person", surface))
        return surface

    def org(self, unit: Unit, org: Organisation | None = None, full: bool = False) -> str:
        org = org or self.rng.choice(self.world.organisations)
        surface = org.name if full else self.rng.choice([org.name, *org.variants])
        self._mention(unit, Mention(org.id, "organisation", surface))
        return surface

    def date(self, unit: Unit, iso: str | None = None, short: bool = False) -> str:
        iso = iso or self.near()
        surface = short_date(iso, self.language) if short else long_date(iso, self.language)
        self._mention(unit, Mention(iso, "date", surface))
        return surface

    def email(self, unit: Unit, person: Person) -> str:
        self._pii(unit, Pii("email", person.email))
        return person.email

    def phone(self, unit: Unit, person: Person) -> str:
        self._pii(unit, Pii("phone", person.phone))
        return person.phone

    def iban(self, unit: Unit, org: Organisation) -> str:
        if org.iban is None:
            raise ValueError(f"{org.id} has no IBAN")
        self._pii(unit, Pii("iban", org.iban))
        return org.iban

    @staticmethod
    def _mention(unit: Unit, mention: Mention) -> None:
        if mention not in unit.mentions:
            unit.mentions.append(mention)

    @staticmethod
    def _pii(unit: Unit, pii: Pii) -> None:
        if pii not in unit.pii:
            unit.pii.append(pii)

    # --- text -----------------------------------------------------------------

    def fill(self, unit: Unit, template: str, **fixed: str) -> str:
        """Replace the slots of ``template``, recording what ends up in ``unit``."""
        chosen: dict[str, Person] = {}
        concepts: dict[str, Concept] = {}

        def slot(match: re.Match[str]) -> str:
            name = match.group(1)
            if name in fixed:
                return fixed[name]
            if name in ("person", "person2"):
                taken = {p.id for p in chosen.values()}
                chosen[name] = self.rng.choice([p for p in self.people if p.id not in taken])
                return self.person(unit, chosen[name])
            if name in ("concept", "concept2"):
                taken = {c.id for c in concepts.values()}
                concepts[name] = self.rng.choice([c for c in self.concepts if c.id not in taken])
                return concepts[name].surface(self.language)
            if name == "org":
                return self.org(unit)
            if name == "date":
                return self.date(unit)
            if name == "amount":
                return self.amount()
            if name == "count":
                return str(self.rng.randint(3, 97))
            if name == "wp":
                number = self.rng.choice(self.world.work_packages).id.rsplit(":", 1)[1]
                return f"{'work package' if self.language == 'en' else 'lot'} {number}"
            raise KeyError(f"unknown slot {{{name}}} in {template!r}")

        text = _SLOT.sub(slot, template)
        return text[:1].upper() + text[1:]

    def sentence(self, unit: Unit) -> str:
        core = self.fill(unit, self.draw("sentences"))
        if self.rng.random() < 0.55:
            tail = self.fill(unit, self.draw("tails"))
            tail = tail[:1].lower() + tail[1:]
            # No space before a comma; French (not English) puts one before a semicolon.
            glued = tail[0] == "," or (tail[0] == ";" and self.language != "fr")
            core = core.rstrip(".") + ("" if glued else " ") + tail
        return core

    def prose(self, unit: Unit, words: int | None = None) -> None:
        """Add paragraphs until the unit holds at least ``words`` words of body text.

        The default keeps every filled unit clearly above the 30-word "poor fragment" limit.
        """
        target = words or self.rng.randint(48, 95)
        while unit.body_words() < target:
            count = self.rng.randint(2, 3)
            unit.paragraphs.append(" ".join(self.sentence(unit) for _ in range(count)))

    def ku(
        self,
        unit: Unit,
        ku_type: str,
        concept: Concept | None = None,
        decider: Person | None = None,
        **fixed: str,
    ) -> KnowledgeUnit:
        """Write one knowledge unit's statement into ``unit`` and record it."""
        concept = concept or self.rng.choice(self.concepts)
        fixed.setdefault("subject", concept.surface(self.language))
        fixed.setdefault("choice", self.draw("choices"))
        if ku_type == "definition":
            fixed.setdefault(
                "definition",
                concept.definition_en if self.language == "en" else concept.definition,
            )
        deciders: list[str] = []
        template = self.draw(f"ku_{ku_type}")
        if "{decider}" in template:
            decider = decider or self.rng.choice(self.people)
            fixed["decider"] = self.person(unit, decider, full=True)
            deciders = [decider.id]
        self._ku_count += 1
        ku = KnowledgeUnit(
            id=f"ku:{self.key}:{self._ku_count}",
            type=ku_type,
            statement=self.fill(unit, template, **fixed),
            about=[concept.id],
            decided_by=deciders,
            date=self.day,
        )
        unit.paragraphs.append(ku.statement)
        unit.kus.append(ku)
        return ku
