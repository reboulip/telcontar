"""The ``sirh`` corpus: a French (with some English) IS/IT project, profile ``is_it_project``.

An HR information system rollout with work packages, steering committees and suppliers. S is not
a subset of M or L: every size shares the world but draws its own documents, so a held-out set
taken from M never contains a document of S.
"""

from __future__ import annotations

import random
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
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

NAME = "sirh"
SIZES = {"S": 150, "M": 2000, "L": 10000}
ENGLISH_SHARE = 0.15
_BANK_PATH = Path(__file__).resolve().parents[1] / "banks" / "sirh.toml"


@cache
def bank() -> dict[str, Any]:
    return tomllib.loads(_BANK_PATH.read_text(encoding="utf-8"))


# --- World --------------------------------------------------------------------


def _fake_iban(number: int) -> str:
    """A French-format IBAN of a non-existent bank (code 99999) with a valid mod-97 key."""
    account = f"9999900000{number:011d}00"
    key = 98 - int(account + "152700") % 97  # "FR00" with F=15, R=27
    raw = f"FR{key:02d}{account}"
    return " ".join(raw[i : i + 4] for i in range(0, len(raw), 4))


def _second_thursday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(3 - first.weekday()) % 7 + 7)


def build_world(seed: int) -> World:
    data = bank()
    rng = rng_for(seed, NAME, "world")
    organisations = [
        Organisation(
            id=o["id"],
            name=o["name"],
            variants=o["variants"],
            kind=o["kind"],
            domain=o["domain"],
            iban=_fake_iban(rng.randrange(10**9)) if o["kind"] == "supplier" else None,
        )
        for o in data["organisations"]
    ]
    domains = {o.id: o.domain for o in organisations}
    phones = rng.sample(range(10_000), len(data["people"]))
    people = [
        Person(
            id=f"p:{ascii_slug(f'{first} {last}')}",
            first=first,
            last=last,
            gender=gender,
            role=role,
            organisation=org,
            email=f"{ascii_slug(first)}.{ascii_slug(last)}@{domains[org]}",
            phone=f"01 99 00 {number // 100:02d} {number % 100:02d}",
        )
        for (first, last, gender, role, org), number in zip(data["people"], phones, strict=True)
    ]
    concepts = [
        Concept(**{**c, "broader": c.get("broader"), "alt_labels": c["alt_labels"]})
        for c in data["concepts"]
    ]
    work_packages = [WorkPackage(**wp) for wp in data["work_packages"]]

    start, end = data["period"]
    events = [
        Event(f"e:milestone_{n}", kind, day, label, about)
        for n, (day, kind, label, about) in enumerate(data["milestones"], start=1)
    ]
    year, month = date.fromisoformat(start).year, date.fromisoformat(start).month
    number = 0
    while (day := _second_thursday(year, month)).isoformat() <= end:
        number += 1
        about = sorted(c.id for c in rng.sample(concepts, 2))
        events.append(
            Event(
                f"e:copil_{number}",
                "meeting",
                day.isoformat(),
                f"Comité de pilotage n°{number}",
                about,
            )
        )
        year, month = (year, month + 1) if month < 12 else (year + 1, 1)
    events.sort(key=lambda e: (e.date, e.id))

    relations = [WorldRelation("MEMBER_OF", p.id, p.organisation, start) for p in people]
    for wp in work_packages:
        relations.append(WorldRelation("SUPPLIES", wp.supplier, wp.id, start))
        if wp.id != "wp:2":
            relations.append(WorldRelation("LEADS", wp.lead, wp.id, start))
    # Ended relations: a change of lead and a change of supplier during the project.
    relations += [
        WorldRelation("LEADS", "p:gaelle_tanguy", "wp:2", start, "2026-03-31"),
        WorldRelation("LEADS", "p:nadia_belkacem", "wp:2", "2026-04-01"),
        WorldRelation("SUPPLIES", "o:orsel", "wp:5", start, "2026-01-31"),
    ]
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


@dataclass
class Draft:
    """What a template works with: the composer, the labels and the facts of one document."""

    c: Composer
    world: World
    day: str
    index: int
    wp: WorkPackage
    topic: Concept
    format: str
    template: str

    def __post_init__(self) -> None:
        self.bank = self.c.bank
        self.labels = self.c.bank["labels"]
        self.authors: list[str] = []
        self.title = ""
        self.email: EmailHeaders | None = None

    @property
    def rng(self) -> random.Random:
        return self.c.rng

    def head(self, number: int | str = 0, org: Organisation | None = None) -> Unit:
        """The opening unit, headed by the document title."""
        unit = Unit()
        pattern = self.bank["titles"][self.template]
        values = {"number": str(number), "topic": self.topic.surface(self.c.language)}
        values["wp"] = self.wp.label.split(" — ")[0]
        if "{date}" in pattern:
            values["date"] = self.c.date(unit, self.day)
        if org is not None:
            values["org"] = self.c.org(unit, org, full=True)
        self.title = unit.heading = self.c.fill(unit, pattern, **values)
        return unit

    def byline(self, unit: Unit, person: Person | None = None) -> None:
        person = person or self.rng.choice(self.c.people)
        self.authors = [person.id]
        unit.paragraphs.append(
            self.labels["author"].format(
                name=self.c.person(unit, person, full=True),
                date=self.c.date(unit, self.day, short=True),
            )
        )

    def headings(self, pool: str, count: int) -> list[str]:
        return self.rng.sample(self.bank["sections"][pool], count)

    def sections(self, count: int, pool: str = "generic", level: int = 1) -> list[Unit]:
        units = []
        for heading in self.headings(pool, count):
            unit = Unit(heading=heading, level=level)
            self.c.prose(unit)
            units.append(unit)
        return units

    def kus(self, units: list[Unit], *types: str) -> None:
        """Spread one knowledge unit of each type over the (already filled) units."""
        hosts = self.rng.sample(units, min(len(units), len(types)))
        for number, ku_type in enumerate(types):
            concept = self.topic if number == 0 else None
            ku = self.c.ku(hosts[number % len(hosts)], ku_type, concept=concept)
            ku.date = self.day  # a committee document has the date of its meeting

    def table(
        self, unit: Unit, kind: str, rows: int, row: Callable[[Unit, int], list[str]]
    ) -> None:
        unit.table = [list(self.bank["columns"][kind])]
        unit.table += [row(unit, number) for number in range(1, rows + 1)]

    def agenda(self) -> Unit:
        unit = Unit(heading=self.labels["agenda"])
        unit.paragraphs = self.rng.sample(self.bank["sections"]["agenda_items"], 4)
        return unit

    def concept_name(self) -> str:
        return self.rng.choice(self.world.concepts).surface(self.c.language)

    def word(self) -> str:
        return self.rng.choice(self.labels["filler_words"])


def _copil_number(d: Draft) -> tuple[int, str]:
    meetings = [e for e in d.world.events if e.id.startswith("e:copil_")]
    event = d.rng.choice(meetings)
    return int(event.id.rsplit("_", 1)[1]), event.date


def copil_support(d: Draft) -> list[Unit]:
    number, d.day = _copil_number(d)
    cover = d.head(number)
    d.byline(cover, d.world.person("p:julien_ferrand"))
    slides = d.sections(d.rng.randint(11, 15) if d.format == "pptx" else d.rng.randint(9, 12))
    d.kus(slides, "decision", "decision", "risk", "reference_figure")
    if d.format == "pptx":
        for slide in d.rng.sample(slides, 3):
            slide.notes = [d.c.sentence(slide)]
    return [cover, d.agenda(), *slides]


def workshop_support(d: Draft) -> list[Unit]:
    cover = d.head()
    d.byline(cover)
    slides = d.sections(d.rng.randint(10, 15))
    d.kus(slides, "lesson", "requirement")
    return [cover, d.agenda(), *slides]


def copil_minutes(d: Draft) -> list[Unit]:
    number, d.day = _copil_number(d)
    cover = d.head(number)
    d.byline(cover)
    attendees = Unit(heading=d.labels["attendees"], level=2)

    def row(unit: Unit, n: int) -> list[str]:
        person = d.c.people[n - 1]
        return [
            d.c.person(unit, person, full=True),
            d.c.org(unit, d.world.organisation(person.organisation), full=True),
        ]

    d.table(attendees, "attendees", len(d.c.people), row)
    d.c.prose(attendees)
    body = d.sections(d.rng.randint(8, 11), level=2)
    types = ["decision"] * d.rng.randint(2, 3) + ["commitment"] * d.rng.randint(1, 2)
    d.kus(body, *types)
    return [cover, attendees, *body]


def arbitration_record(d: Draft) -> list[Unit]:
    cover = d.head()
    d.byline(cover, d.world.person("p:claire_marchand"))
    body = d.sections(d.rng.randint(5, 8), level=2)
    d.kus(body, "decision", "decision")
    return [cover, *body]


def architecture_file(d: Draft) -> list[Unit]:
    cover = d.head()
    d.byline(cover)
    d.c.prose(cover)
    body = d.sections(d.rng.randint(8, 10), "architecture", level=2)
    d.kus(body, "architecture_principle", "decision", "definition", "architecture_principle")
    return [cover, *body]


def specification(d: Draft) -> list[Unit]:
    cover = d.head()
    d.byline(cover)
    body = d.sections(d.rng.randint(9, 13), level=2)
    d.kus(body, "requirement", "definition", "requirement", "requirement")
    return [cover, *body]


def official_draft(d: Draft) -> list[Unit]:
    cover = d.head()
    d.byline(cover)
    d.c.prose(cover)
    body = d.sections(d.rng.randint(8, 11), level=2)
    d.kus(body, "principle", "principle")
    return [cover, *body]


def formal_note(d: Draft) -> list[Unit]:
    cover = d.head()
    d.byline(cover, d.world.person("p:claire_marchand"))
    d.c.prose(cover)
    body = d.sections(d.rng.randint(5, 8), level=2)
    d.kus(body, "decision", "principle")
    return [cover, *body]


def supplier_contract(d: Draft) -> list[Unit]:
    supplier = d.world.organisation(d.wp.supplier)
    cover = d.head(org=supplier)
    client = d.world.organisation("o:valmere")
    cover.paragraphs.append(
        d.labels["parties"].format(
            client=d.c.org(cover, client, full=True),
            supplier=d.c.org(cover, supplier, full=True),
        )
    )
    articles = d.sections(d.rng.randint(7, 9), "contract", level=2)
    d.kus(articles, "commitment", "reference_figure", "requirement")
    contact = d.rng.choice([p for p in d.world.people if p.organisation == supplier.id])
    articles[-1].paragraphs.append(
        d.labels["billing_contact"].format(
            name=d.c.person(articles[-1], contact, full=True),
            email=d.c.email(articles[-1], contact),
        )
    )
    articles[-1].paragraphs.append(
        d.labels["payment"].format(iban=d.c.iban(articles[-1], supplier))
    )
    return [cover, *articles]


def invoice(d: Draft) -> list[Unit]:
    supplier = d.world.organisation(d.wp.supplier)
    number = f"{d.day[:4]}-{d.rng.randrange(1000, 99999):05d}"
    first = d.head(number, org=supplier)
    client = d.c.org(first, d.world.organisation("o:valmere"), full=True)
    first.paragraphs.append(
        d.labels["parties"].format(client=client, supplier=d.c.org(first, supplier, full=True))
    )
    first.paragraphs.append(
        d.labels["invoice_ref"].format(number=number, date=d.c.date(first, d.day))
    )

    def row(unit: Unit, n: int) -> list[str]:
        item = f"{d.concept_name()} — {d.word()} {d.rng.randrange(100, 999)}"
        return [item, str(d.rng.randint(1, 40)), d.c.amount()]

    d.table(first, "invoice", d.rng.randint(4, 9), row)
    first.paragraphs.append(d.labels["total"].format(amount=d.c.amount()))
    first.paragraphs.append(d.labels["payment"].format(iban=d.c.iban(first, supplier)))
    contact = d.rng.choice([p for p in d.world.people if p.organisation == supplier.id])
    first.paragraphs.append(
        d.labels["billing_contact"].format(
            name=d.c.person(first, contact, full=True), email=d.c.email(first, contact)
        )
    )
    return [first, *d.sections(d.rng.randint(1, 3), "contract", level=2)]


def access_form(d: Draft) -> list[Unit]:
    cover = d.head()
    person = d.rng.choice(d.c.people)
    d.authors = [person.id]
    cover.paragraphs.append(d.labels["requester"].format(name=d.c.person(cover, person, full=True)))
    cover.paragraphs.append(
        d.labels["request_contact"].format(
            email=d.c.email(cover, person), phone=d.c.phone(cover, person)
        )
    )
    access = Unit(heading=d.headings("generic", 1)[0], level=2)

    def row(unit: Unit, n: int) -> list[str]:
        return [d.concept_name(), f"P{d.rng.randrange(100, 999)}", d.word()]

    d.table(access, "access", d.rng.randint(3, 8), row)
    d.c.prose(access)
    approval = Unit(heading=d.headings("contract", 1)[0], level=2)
    approver = d.rng.choice([p for p in d.world.people if p.id != person.id])
    approval.paragraphs.append(
        d.labels["approver"].format(
            name=d.c.person(approval, approver, full=True), date=d.c.date(approval)
        )
    )
    d.c.prose(approval)
    return [cover, access, approval]


def _tabular(d: Draft, kind: str, rows: int, row: Callable, *ku_types: str) -> list[Unit]:
    data, notes = (Unit(sheet=name, heading=name) for name in d.bank["sheets"][kind])
    d.head()  # sets the title; a workbook shows it in its metadata only
    d.table(data, kind, rows, row)
    d.c.prose(notes)
    d.kus([notes], *ku_types)
    return [data, notes]


def planning(d: Draft) -> list[Unit]:
    def row(unit: Unit, n: int) -> list[str]:
        return [
            f"J{n:02d} {d.concept_name()}",
            d.rng.choice(d.world.work_packages).id.replace("wp:", "WP"),
            d.c.person(unit, d.rng.choice(d.c.people), full=True),
            d.c.date(unit, short=True),
            d.rng.choice(d.labels["statuses"]),
        ]

    return _tabular(d, "planning", d.rng.randint(8, 22), row, "commitment")


def budget(d: Draft) -> list[Unit]:
    def row(unit: Unit, n: int) -> list[str]:
        supplier = d.rng.choice([o for o in d.world.organisations if o.kind == "supplier"])
        return [
            f"{n:02d} {d.concept_name()}",
            d.c.org(unit, supplier),
            d.c.amount(),
            d.c.amount(),
            d.word(),
        ]

    return _tabular(d, "budget", d.rng.randint(8, 20), row, "reference_figure")


def risk_register(d: Draft) -> list[Unit]:
    def row(unit: Unit, n: int) -> list[str]:
        return [
            f"R{d.rng.randrange(100, 999)}-{n}",
            f"{d.concept_name()} : {d.word()}",
            d.rng.choice(d.labels["levels"]),
            d.c.person(unit, d.rng.choice(d.c.people), full=True),
            d.c.date(unit, short=True),
        ]

    return _tabular(d, "risk", d.rng.randint(6, 15), row, "risk", "risk")


def anomaly_export(d: Draft) -> list[Unit]:
    unit = Unit()
    d.head()

    def row(u: Unit, n: int) -> list[str]:
        return [
            f"AN-{d.rng.randrange(1000, 99999)}",
            d.concept_name(),
            d.rng.choice(d.labels["levels"]),
            d.rng.choice(d.labels["statuses"]),
            d.c.person(u, d.rng.choice(d.world.people), full=True),
            d.c.date(u, short=True),
        ]

    d.table(unit, "anomaly", d.rng.randint(15, 60), row)
    return [unit]


def email(d: Draft) -> list[Unit]:
    sender, recipient, copied = d.rng.sample(d.c.people, 3)
    with_copy = d.rng.random() < 0.5
    unit = Unit()
    d.head()
    d.authors = [sender.id]
    addresses = []
    for person in (sender, recipient, copied)[: 3 if with_copy else 2]:
        addresses.append(f"{d.c.person(unit, person, full=True)} <{d.c.email(unit, person)}>")
    subject = d.c.fill(
        unit,
        d.bank["titles"]["email"],
        topic=d.topic.surface(d.c.language),
        date=d.c.date(unit, d.day),
    )
    d.title = subject
    stamp = date.fromisoformat(d.day)
    weekday = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[stamp.weekday()]
    month = long_date(d.day, "en").split()[1][:3]
    clock = f"{d.rng.randint(8, 18):02d}:{d.rng.randrange(60):02d}:00"
    d.email = EmailHeaders(
        sender=addresses[0],
        to=[addresses[1]],
        cc=addresses[2:],
        subject=subject,
        date=f"{weekday}, {stamp.day:02d} {month} {stamp.year} {clock} +0000",
        message_id=f"<{d.rng.getrandbits(64):016x}@{sender.email.split('@')[1]}>",
    )
    unit.paragraphs.append(d.labels["greeting"].format(name=d.c.person(unit, recipient)))
    d.c.prose(unit)
    if d.rng.random() < 0.5:
        d.c.ku(unit, "commitment", concept=d.topic, decider=sender)
    signature = [
        d.labels["closing"],
        d.c.person(unit, sender, full=True),
        d.c.org(unit, d.world.organisation(sender.organisation), full=True),
        d.labels["phone"].format(phone=d.c.phone(unit, sender)),
    ]
    unit.paragraphs.append("\n".join(signature))
    return [unit]


def meeting_notes(d: Draft) -> list[Unit]:
    cover = d.head()
    d.c.prose(cover)
    count = d.rng.randint(7, 11) if d.format == "md" else d.rng.randint(2, 5)
    body = d.sections(count, level=2)
    if d.rng.random() < 0.6:
        d.kus(body, "lesson")
    return [cover, *body]


def screenshot(d: Draft) -> list[Unit]:
    d.title = d.bank["titles"]["screenshot"].format(number=d.index)
    return []


@dataclass(frozen=True)
class Template:
    build: Callable[[Draft], list[Unit]]
    type: str
    generic_type: str
    category: str
    value_class: str
    folders: tuple[str, ...]
    formats: dict[str, int]  # format -> weight in the corpus (all templates sum to about 100)


_T = Template
TEMPLATES: dict[str, Template] = {
    "copil_support": _T(copil_support, "support_copil", "presentation", "governance/steering",
        "contextual", ("Gouvernance/COPIL", "COPIL"), {"pptx": 11, "pdf": 3}),
    "workshop_support": _T(workshop_support, "support_reunion", "presentation",
        "delivery/workshops", "contextual", ("Ateliers", "Réalisation/Ateliers"), {"pptx": 9}),
    "copil_minutes": _T(copil_minutes, "releve_de_decision", "minutes", "governance/steering",
        "reference", ("Gouvernance/Comptes rendus", "COPIL"), {"docx": 8, "pdf": 4}),
    "arbitration_record": _T(arbitration_record, "releve_de_decision", "minutes",
        "governance/arbitration", "reference", ("Gouvernance/Arbitrages",), {"docx": 3}),
    "architecture_file": _T(architecture_file, "document_de_travail", "report",
        "design/architecture", "reference", ("Conception/Architecture", "Technique"),
        {"docx": 4, "md": 3}),
    "specification": _T(specification, "document_de_travail", "report", "design/specifications",
        "useful", ("Conception/Spécifications", "Specs"), {"docx": 5, "pdf": 3}),
    "official_draft": _T(official_draft, "draft_officiel", "report", "communication",
        "contextual", ("Communication/Brouillons",), {"docx": 4}),
    "formal_note": _T(formal_note, "communication_formelle", "correspondence", "communication",
        "reference", ("Communication", "Communication/Diffusion"), {"pdf": 4, "docx": 2}),
    "supplier_contract": _T(supplier_contract, "autre", "contract", "procurement/contracts",
        "reference", ("Achats/Contrats", "Contrats"), {"pdf": 3}),
    "invoice": _T(invoice, "autre", "invoice", "procurement/invoices", "useful",
        ("Achats/Factures", "Factures"), {"pdf": 4}),
    "access_form": _T(access_form, "autre", "form", "management/forms", "useful",
        ("Administration/Habilitations",), {"docx": 3}),
    "planning": _T(planning, "document_de_travail", "spreadsheet", "management/planning",
        "contextual", ("Pilotage/Planning", "Pilotage"), {"xlsx": 3}),
    "budget": _T(budget, "document_de_travail", "spreadsheet", "management/budget", "useful",
        ("Pilotage/Budget", "Pilotage"), {"xlsx": 3}),
    "risk_register": _T(risk_register, "document_de_travail", "spreadsheet", "management/risks",
        "useful", ("Pilotage/Risques",), {"xlsx": 2}),
    "anomaly_export": _T(anomaly_export, "autre", "spreadsheet", "delivery/testing", "no_value",
        ("Recette/Exports", "Recette"), {"csv": 3}),
    "email": _T(email, "echanges", "correspondence", "working/correspondence", "contextual",
        ("Échanges", "Mails"), {"eml": 11}),
    "meeting_notes": _T(meeting_notes, "notes", "other", "working/notes", "contextual",
        ("Notes", "Divers/Notes"), {"md": 3, "txt": 4}),
    "screenshot": _T(screenshot, "autre", "other", "delivery/testing", "no_value",
        ("Divers", "Recette/Captures"), {"png": 2}),
}  # fmt: skip

_APPLICATIONS = {
    "docx": "Microsoft Office Word",
    "pptx": "Microsoft Office PowerPoint",
    "xlsx": "Microsoft Excel",
    "pdf": "Microsoft Word",
}


def quotas(count: int) -> list[tuple[str, str]]:
    """Exactly ``count`` (template, format) pairs in proportion to the weights."""
    weights = {(n, f): w for n, t in TEMPLATES.items() for f, w in t.formats.items()}
    total = sum(weights.values())
    shares = {pair: count * weight // total for pair, weight in weights.items()}
    remainders = sorted(weights, key=lambda p: (-(count * weights[p] % total), p))
    for pair in remainders[: count - sum(shares.values())]:
        shares[pair] += 1
    return [pair for pair, share in shares.items() for _ in range(share)]


def _file_name(d: Draft, rng: random.Random) -> str:
    title, day = d.title, d.day
    style = rng.randrange(4)
    if style == 0:
        return f"{day}_{safe_name(title, 60)}"
    if style == 1:
        return f"{safe_name(title, 60)} - {short_date(day).replace('/', '-')}"
    if style == 2:
        return f"{day.replace('-', '')}_{ascii_slug(title)[:60]}"
    return safe_name(title)


def make_document(
    world: World, seed: int, key: str, index: int, template: str, fmt: str, language: str
) -> DocSpec:
    """Draw one document. Phenomena may call this to add documents of a given shape."""
    rng = rng_for(seed, NAME, key)
    start, end = (date.fromisoformat(d) for d in world.period)
    day = (start + timedelta(days=rng.randrange((end - start).days + 1))).isoformat()
    wp = rng.choice(world.work_packages)
    topic = world.concept(rng.choice(wp.concepts))
    others = [c for c in world.concepts if c.id != topic.id]
    composer = Composer(
        world,
        rng,
        key,
        language,
        bank()[language],
        day,
        people=rng.sample(world.people, 6),
        concepts=[topic, *rng.sample(others, 4)],
    )
    info = TEMPLATES[template]
    draft = Draft(composer, world, day, index, wp, topic, fmt, template)
    units = info.build(draft)

    created = f"{draft.day}T{rng.randint(7, 18):02d}:{rng.randrange(60):02d}:00Z"
    later = date.fromisoformat(draft.day) + timedelta(days=rng.randrange(0, 6))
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
    folder = rng.choice(info.folders)
    return DocSpec(
        key=key,
        path=f"{folder}/{_file_name(draft, rng)}.{fmt}",
        format=fmt,
        template=template,
        type=info.type,
        generic_type=info.generic_type,
        language=None if fmt == "png" else language,
        category=info.category,
        date=None if fmt == "png" else draft.day,
        title=draft.title,
        authors=draft.authors,
        value_class=info.value_class,
        fs_mtime=modified,
        units=units,
        metadata=metadata,
        email=draft.email,
        image_seed=f"{seed}:{key}" if fmt == "png" else "",
    )


def unique_path(path: str, taken: set[str]) -> str:
    """Suffix `` (2)``, `` (3)``, ... until the path is free, ignoring case; records it."""
    stem, dot, extension = path.rpartition(".")
    candidate, number = path, 1
    while candidate.casefold() in taken:
        number += 1
        candidate = f"{stem} ({number}){dot}{extension}"
    taken.add(candidate.casefold())
    return candidate


def base_documents(world: World, seed: int, size: str, count: int) -> list[DocSpec]:
    rng = rng_for(seed, NAME, f"plan:{size}")
    pairs = quotas(count)
    rng.shuffle(pairs)
    textual = [n for n, (_, fmt) in enumerate(pairs) if fmt != "png"]
    english = set(rng.sample(textual, round(count * ENGLISH_SHARE)))
    docs: list[DocSpec] = []
    taken: set[str] = set()
    for number, (template, fmt) in enumerate(pairs, start=1):
        language = "en" if number - 1 in english else "fr"
        doc = make_document(world, seed, f"{size}:{number:05d}", number, template, fmt, language)
        doc.path = unique_path(doc.path, taken)
        docs.append(doc)
    return docs


CORPUS = Corpus(
    name=NAME,
    profile="is_it_project",
    sizes=SIZES,
    build_world=build_world,
    base_documents=base_documents,
    phenomena=standard_phenomena(bank),
)
