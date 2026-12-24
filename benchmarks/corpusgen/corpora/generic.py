"""A corpus described entirely by its TOML bank: world, templates and texts.

``household`` and ``labo`` are built this way. A template names its profile type, its folders and
formats, and one of four styles (``document``, ``tabular``, ``email``, ``image``); the bank holds
the words, per language.
"""

from __future__ import annotations

import random
import re
import tomllib
from collections.abc import Callable
from datetime import date, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from benchmarks.corpusgen.compose import Composer
from benchmarks.corpusgen.model import (
    Concept,
    DocSpec,
    EmailHeaders,
    Event,
    Metadata,
    Organisation,
    Person,
    Unit,
    WorkPackage,
    World,
    WorldRelation,
)
from benchmarks.corpusgen.phenomena import standard_phenomena
from benchmarks.corpusgen.pipeline import Corpus
from benchmarks.corpusgen.rng import rng_for
from benchmarks.corpusgen.text import ascii_slug, long_date, safe_name, short_date

_BANKS = Path(__file__).resolve().parents[1] / "banks"
_SLOT = re.compile(r"\{(\w+)\}")
_APPLICATIONS = {
    "docx": "Microsoft Office Word",
    "pptx": "Microsoft Office PowerPoint",
    "xlsx": "Microsoft Excel",
    "pdf": "Microsoft Word",
}
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@cache
def load_bank(name: str) -> dict[str, Any]:
    return tomllib.loads((_BANKS / f"{name}.toml").read_text(encoding="utf-8"))


# --- World --------------------------------------------------------------------


def fake_iban(country: str, bban: str) -> str:
    """An IBAN with a valid mod-97 key; ``bban`` names a bank that does not exist."""
    digits = "".join(str(int(char, 36)) for char in f"{bban}{country}00")
    raw = f"{country}{98 - int(digits) % 97:02d}{bban}"
    return " ".join(raw[i : i + 4] for i in range(0, len(raw), 4))


def build_world(name: str, seed: int) -> World:
    data = load_bank(name)
    rng = rng_for(seed, name, "world")
    iban = data["iban"]
    organisations = [
        Organisation(
            id=o["id"],
            name=o["name"],
            variants=o["variants"],
            kind=o["kind"],
            domain=o["domain"],
            iban=fake_iban(
                iban["country"],
                f"{iban['bank']}{rng.randrange(10 ** iban['digits']):0{iban['digits']}d}",
            )
            if o["kind"] == "supplier"
            else None,
        )
        for o in data["organisations"]
    ]
    domains = {o.id: o.domain for o in organisations}
    numbers = rng.sample(range(1000), len(data["people"]))
    honorifics = data.get("honorifics")  # German "Frau" / "Herr"
    people = [
        Person(
            id=f"p:{ascii_slug(f'{first} {last}')}",
            first=first,
            last=last,
            gender=gender,
            role=role,
            organisation=org,
            email=f"{ascii_slug(first)}.{ascii_slug(last)}@{domains[org]}",
            phone=data["phone_format"].format(number),
            extra_variants=(f"{honorifics[gender]} {last}",) if honorifics else (),
        )
        for (first, last, gender, role, org), number in zip(data["people"], numbers, strict=True)
    ]
    concepts = [Concept(**{"broader": None, **c}) for c in data["concepts"]]
    work_packages = [WorkPackage(**wp) for wp in data["work_packages"]]
    events = [
        Event(f"e:milestone_{n}", kind, day, label, about)
        for n, (day, kind, label, about) in enumerate(data["milestones"], start=1)
    ]
    start, end = data["period"]
    relations = [WorldRelation("MEMBER_OF", p.id, p.organisation, start) for p in people]
    relations += [WorldRelation("LEADS", wp.lead, wp.id, start) for wp in work_packages]
    relations += [WorldRelation("SUPPLIES", wp.supplier, wp.id, start) for wp in work_packages]
    relations += [WorldRelation(*row) for row in data["ended_relations"]]
    return World(
        theme=data["theme"],
        period=(start, end),
        main_actors=data["main_actors"],
        people=people,
        organisations=organisations,
        concepts=concepts,
        events=events,
        work_packages=work_packages,
        relations=relations,
        taxonomy=data["taxonomy"],
    )


# --- Documents ----------------------------------------------------------------


class _Draft:
    def __init__(
        self,
        data: dict[str, Any],
        world: World,
        rng: random.Random,
        key: str,
        template: str,
        fmt: str,
        language: str,
    ) -> None:
        self.info = data["templates"][template]
        self.template, self.format, self.language = template, fmt, language
        self.world, self.rng = world, rng
        start, end = (date.fromisoformat(d) for d in world.period)
        self.day = (start + timedelta(days=rng.randrange((end - start).days + 1))).isoformat()
        package = rng.choice(world.work_packages)
        self.topic = world.concept(rng.choice(package.concepts))
        pool = self.info.get("pool", "general")
        table = data[language]
        self.bank = {**table, "sentences": table["sentences"] + table["family"].get(pool, [])}
        self.labels = table["labels"]
        self.pool = pool
        org_id = rng.choice(self.info.get("issuers") or [package.supplier])
        self.org = world.organisation(org_id)
        members = [p for p in world.people if world.organisation(p.organisation).kind == "client"]
        others = [p for p in world.people if p not in members]
        self.holder = rng.choice(members)
        self.member = rng.choice([p for p in members if p != self.holder])
        self.contact = rng.choice([p for p in others if p.organisation == org_id] or others)
        concepts = [c for c in world.concepts if c.id != self.topic.id]
        self.c = Composer(
            world,
            rng,
            key,
            language,
            self.bank,
            self.day,
            people=rng.sample(world.people, min(6, len(world.people))),
            concepts=[self.topic, *rng.sample(concepts, 4)],
        )
        self.number = f"{self.day[:4]}-{rng.randrange(1000, 99999):05d}"
        self.authors: list[str] = []
        self.title = ""
        self.email: EmailHeaders | None = None

    def write(self, unit: Unit, text: str) -> str:
        """Fill the slots of ``text``, recording in ``unit`` what the text states."""
        c = self.c
        makers: dict[str, Callable[[], str]] = {
            "holder": lambda: c.person(unit, self.holder, full=True),
            "holder_email": lambda: c.email(unit, self.holder),
            "holder_phone": lambda: c.phone(unit, self.holder),
            "member": lambda: c.person(unit, self.member, full=True),
            "contact": lambda: c.person(unit, self.contact, full=True),
            "contact_email": lambda: c.email(unit, self.contact),
            "contact_phone": lambda: c.phone(unit, self.contact),
            "org": lambda: c.org(unit, self.org, full=True),
            "org_iban": lambda: c.iban(unit, self.org),
            "number": lambda: self.number,
            "date": lambda: c.date(unit, self.day),
            "day": lambda: c.date(unit, self.day, short=True),
            "later": lambda: c.date(unit),
            "topic": lambda: self.topic.surface(self.language),
            "amount": c.amount,
        }
        names = dict.fromkeys(_SLOT.findall(text))  # ordered: never iterate a set
        return c.fill(unit, text, **{n: makers[n]() for n in names if n in makers})

    def blocks(self, unit: Unit, names: list[str]) -> None:
        for name in names:
            unit.paragraphs.append(self.write(unit, self.bank["blocks"][name]))

    def settle(self, unit: Unit) -> None:
        """Keep a unit clearly poor (under 22 words) or clearly not (45 or more)."""
        if 22 <= unit.body_words() < 45:
            self.c.prose(unit, 45)

    def head(self) -> Unit:
        unit = Unit()
        self.title = unit.heading = self.write(unit, self.bank["titles"][self.template])
        return unit

    def author_person(self) -> Person | None:
        role = self.info.get("author", "none")
        return {"holder": self.holder, "contact": self.contact}.get(role)

    def cell(self, unit: Unit, kind: str) -> str:
        c, rng = self.c, self.rng
        if kind == "date":
            return c.date(unit, short=True)
        if kind == "label":
            return f"{rng.choice(self.bank['items'][self.pool])} {rng.randrange(10, 9999)}"
        if kind == "concept":
            return rng.choice(self.world.concepts).surface(self.language)
        if kind == "amount":
            return c.amount()
        if kind == "number":
            return str(rng.randint(1, 9999))
        if kind == "value":
            # a decimal point in every language: a reader that splits a CSV on commas stays right
            return f"{rng.uniform(0, 60):.2f}"
        if kind == "ref":
            return f"R-{rng.randrange(10000, 99999)}"
        if kind == "person":
            return c.person(unit, rng.choice(c.people), full=True)
        if kind == "org":
            return c.org(unit, self.org)
        if kind in ("word", "status", "level"):
            pool = {"word": "filler_words", "status": "statuses", "level": "levels"}[kind]
            return rng.choice(self.labels[pool])
        raise KeyError(f"unknown cell kind {kind!r}")

    def table(self, unit: Unit) -> None:
        name = self.info["table"]
        unit.table = [list(self.bank["columns"][name])]
        for _ in range(self.rng.randint(*self.info["rows"])):
            unit.table.append([self.cell(unit, kind) for kind in self.info["cells"]])

    def kus(self, units: list[Unit]) -> None:
        types = self.info.get("kus", [])
        if not types or self.rng.random() >= self.info.get("ku_share", 1.0):
            return
        hosts = self.rng.sample(units, min(len(units), len(types)))
        for number, ku_type in enumerate(types):
            concept = self.topic if number == 0 else None
            self.c.ku(hosts[number % len(hosts)], ku_type, concept=concept)

    # --- styles ---------------------------------------------------------------

    def document(self) -> list[Unit]:
        info = self.info
        cover = self.head()
        author = self.author_person()
        if author:
            self.authors = [author.id]
            cover.paragraphs.append(
                self.labels["author"].format(
                    name=self.c.person(cover, author, full=True),
                    date=self.c.date(cover, self.day, short=True),
                )
            )
        self.blocks(cover, info.get("cover", []))
        self.settle(cover)
        count = self.rng.randint(*info["sections"])
        body = []
        for heading in self.rng.sample(self.bank["sections"][self.pool], count):
            unit = Unit(heading=heading, level=2)
            self.c.prose(unit, self.rng.randint(*info.get("words", [48, 90])))
            body.append(unit)
        if "table" in info:
            self.table(body[0] if body else cover)
        self.kus(body or [cover])
        self.blocks(body[-1] if body else cover, info.get("end", []))
        if self.format == "pptx":
            for slide in self.rng.sample(body, min(2, len(body))):
                slide.notes = [self.c.sentence(slide)]
        for unit in (cover, *body):
            self.settle(unit)
        return [cover, *body]

    def tabular(self) -> list[Unit]:
        sheet, notes_sheet = self.bank["sheets"]
        self.head()  # sets the title; a workbook shows it in its metadata only
        data = Unit(sheet=sheet, heading=sheet)
        self.table(data)
        if self.format == "csv":
            return [data]
        notes = Unit(sheet=notes_sheet, heading=notes_sheet)
        self.c.prose(notes)
        self.blocks(notes, self.info.get("end", []))
        self.kus([notes])
        return [data, notes]

    def message(self) -> list[Unit]:
        sender, recipient = self.rng.sample([self.holder, self.contact], 2)
        unit = Unit()
        self.authors = [sender.id]
        addresses = [
            f"{self.c.person(unit, p, full=True)} <{self.c.email(unit, p)}>"
            for p in (sender, recipient)
        ]
        self.title = self.write(unit, self.bank["titles"][self.template])
        stamp = date.fromisoformat(self.day)
        month = long_date(self.day, "en").split()[1][:3]
        clock = f"{self.rng.randint(8, 18):02d}:{self.rng.randrange(60):02d}:00"
        self.email = EmailHeaders(
            sender=addresses[0],
            to=[addresses[1]],
            cc=[],
            subject=self.title,
            date=f"{_WEEKDAYS[stamp.weekday()]}, {stamp.day:02d} {month} {stamp.year} "
            f"{clock} +0000",
            message_id=f"<{self.rng.getrandbits(64):016x}@{sender.email.split('@')[1]}>",
        )
        unit.paragraphs.append(self.labels["greeting"].format(name=self.c.person(unit, recipient)))
        self.blocks(unit, self.info.get("cover", []))
        self.c.prose(unit)
        if self.rng.random() < 0.4 and self.info.get("kus"):
            self.c.ku(unit, self.info["kus"][0], concept=self.topic, decider=sender)
        signature = [
            self.labels["closing"],
            self.c.person(unit, sender, full=True),
            self.labels["phone"].format(phone=self.c.phone(unit, sender)),
        ]
        unit.paragraphs.append("\n".join(signature))
        return [unit]

    def image(self) -> list[Unit]:
        self.title = self.bank["titles"][self.template].format(number=self.number)
        return []

    def build(self) -> list[Unit]:
        return {
            "document": self.document,
            "tabular": self.tabular,
            "email": self.message,
            "image": self.image,
        }[self.info["style"]]()


def _file_name(title: str, day: str, language: str, rng: random.Random) -> str:
    style = rng.randrange(4)
    if style == 0:
        return f"{day}_{safe_name(title, 60)}"
    if style == 1:
        return f"{safe_name(title, 60)} - {short_date(day, language).replace('/', '-')}"
    if style == 2:
        return f"{day.replace('-', '')}_{ascii_slug(title)[:60]}"
    return safe_name(title)


def make_document(
    name: str, world: World, seed: int, key: str, template: str, fmt: str, language: str
) -> DocSpec:
    rng = rng_for(seed, name, key)
    draft = _Draft(load_bank(name), world, rng, key, template, fmt, language)
    units = draft.build()
    info, day = draft.info, draft.day

    created = f"{day}T{rng.randint(7, 18):02d}:{rng.randrange(60):02d}:00Z"
    later = date.fromisoformat(day) + timedelta(days=rng.randrange(0, 6))
    modified = f"{later.isoformat()}T{rng.randint(19, 22):02d}:{rng.randrange(60):02d}:00Z"
    metadata = Metadata()
    if fmt in _APPLICATIONS:
        author = world.person(draft.authors[0]).name if draft.authors else None
        metadata = Metadata(
            title=draft.title,
            author=author,
            last_modified_by=author,
            created=created,
            modified=modified,
            application=_APPLICATIONS[fmt],
        )
    folder = rng.choice(info["folders"])
    return DocSpec(
        key=key,
        path=f"{folder}/{_file_name(draft.title, day, language, rng)}.{fmt}",
        format=fmt,
        template=template,
        type=info["type"],
        generic_type=info["generic"],
        language=None if fmt == "png" else language,
        category=info["category"],
        date=None if fmt == "png" else day,
        title=draft.title,
        authors=draft.authors,
        value_class=info["value"],
        fs_mtime=modified,
        units=units,
        metadata=metadata,
        email=draft.email,
        image_seed=f"{name}:{seed}:{key}" if fmt == "png" else "",
    )


def quotas(templates: dict[str, Any], count: int) -> list[tuple[str, str]]:
    """Exactly ``count`` (template, format) pairs in proportion to the weights."""
    weights = {(n, f): w for n, t in templates.items() for f, w in t["formats"].items()}
    total = sum(weights.values())
    shares = {pair: count * weight // total for pair, weight in weights.items()}
    remainders = sorted(weights, key=lambda p: (-(count * weights[p] % total), p))
    for pair in remainders[: count - sum(shares.values())]:
        shares[pair] += 1
    return [pair for pair, share in shares.items() for _ in range(share)]


def base_documents(name: str, world: World, seed: int, size: str, count: int) -> list[DocSpec]:
    data = load_bank(name)
    rng = rng_for(seed, name, f"plan:{size}")
    pairs = quotas(data["templates"], count)
    rng.shuffle(pairs)
    textual = [n for n, (_, fmt) in enumerate(pairs) if fmt != "png"]
    rng.shuffle(textual)
    languages: dict[int, str] = {}
    remaining = list(textual)
    shares = data["language_shares"]  # percentages; the last language takes the rest
    for number, (language, share) in enumerate(shares.items(), start=1):
        take = len(remaining) if number == len(shares) else round(len(textual) * share / 100)
        languages.update(dict.fromkeys(remaining[:take], language))
        remaining = remaining[take:]

    docs: list[DocSpec] = []
    taken: set[str] = set()
    for number, (template, fmt) in enumerate(pairs, start=1):
        language = languages.get(number - 1, next(iter(shares)))
        doc = make_document(name, world, seed, f"{size}:{number:05d}", template, fmt, language)
        doc.path = unique_path(doc.path, taken)
        docs.append(doc)
    return docs


def unique_path(path: str, taken: set[str]) -> str:
    """Suffix `` (2)``, `` (3)``, ... until the path is free, ignoring case; records it."""
    stem, dot, extension = path.rpartition(".")
    candidate, number = path, 1
    while candidate.casefold() in taken:
        number += 1
        candidate = f"{stem} ({number}){dot}{extension}"
    taken.add(candidate.casefold())
    return candidate


def data_corpus(name: str, profile: str, sizes: dict[str, int]) -> Corpus:
    return Corpus(
        name=name,
        profile=profile,
        sizes=sizes,
        build_world=lambda seed: build_world(name, seed),
        base_documents=lambda world, seed, size, count: base_documents(
            name, world, seed, size, count
        ),
        phenomena=standard_phenomena(lambda: load_bank(name)),
    )
