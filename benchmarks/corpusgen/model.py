"""The data model: the world, the format-neutral content of a document, and the corpus plan.

A document is a list of :class:`Unit`. A unit is the natural fragment of its format (a slide, a
page, a titled section, a sheet, a message). Facts (mentions, personal data, knowledge units) are
attached to units; a writer only says which locator each unit gets, so the ground truth follows.

Writers are pure functions of a :class:`DocSpec`'s content. They never read ``key`` or ``path``,
so a copy of a spec under another path renders to the same bytes (an exact duplicate).
"""

from __future__ import annotations

from dataclasses import dataclass, field

# --- World --------------------------------------------------------------------


@dataclass(frozen=True)
class Person:
    id: str
    first: str
    last: str
    gender: str  # "f" | "m"
    role: str
    organisation: str
    email: str
    phone: str
    extra_variants: tuple[str, ...] = ()  # e.g. the German "Frau X"

    @property
    def name(self) -> str:
        return f"{self.first} {self.last}"

    def variants(self) -> list[str]:
        """Every surface form the generator may write for this person."""
        fr = "Mme" if self.gender == "f" else "M."
        en = "Ms" if self.gender == "f" else "Mr"
        return [
            self.name,
            f"{fr} {self.last}",
            f"{en} {self.last}",
            f"{self.first[0]}. {self.last}",
            *self.extra_variants,
        ]


@dataclass(frozen=True)
class Organisation:
    id: str
    name: str
    variants: list[str]
    kind: str  # client | supplier | authority
    domain: str
    iban: str | None = None


@dataclass(frozen=True)
class Concept:
    id: str
    label: str
    label_en: str
    alt_labels: list[str]
    broader: str | None
    definition: str
    definition_en: str

    def surface(self, language: str) -> str:
        return self.label_en if language == "en" else self.label


@dataclass(frozen=True)
class Event:
    id: str
    type: str  # milestone | meeting | delivery | decision
    date: str
    label: str
    about: list[str]


@dataclass(frozen=True)
class WorkPackage:
    id: str
    label: str
    lead: str
    supplier: str
    concepts: list[str]


@dataclass(frozen=True)
class WorldRelation:
    kind: str
    source: str
    target: str
    valid_from: str
    valid_to: str | None = None


@dataclass
class World:
    theme: str
    period: tuple[str, str]
    main_actors: list[str]
    people: list[Person]
    organisations: list[Organisation]
    concepts: list[Concept]
    events: list[Event]
    work_packages: list[WorkPackage]
    relations: list[WorldRelation]
    taxonomy: list[str]

    def person(self, person_id: str) -> Person:
        return next(p for p in self.people if p.id == person_id)

    def organisation(self, org_id: str) -> Organisation:
        return next(o for o in self.organisations if o.id == org_id)

    def concept(self, concept_id: str) -> Concept:
        return next(c for c in self.concepts if c.id == concept_id)


# --- Document content ---------------------------------------------------------


@dataclass(frozen=True)
class Mention:
    entity: str  # person/organisation id, or the ISO date for kind "date"
    kind: str  # person | organisation | date
    surface: str


@dataclass(frozen=True)
class Pii:
    kind: str  # email | phone | iban | person
    value: str


@dataclass
class KnowledgeUnit:
    id: str
    type: str
    statement: str  # written verbatim in the unit that carries it
    about: list[str]
    decided_by: list[str] = field(default_factory=list)
    date: str | None = None
    validity: str = "in_force"  # in_force | replaced | contradicted


@dataclass
class Unit:
    heading: str = ""
    paragraphs: list[str] = field(default_factory=list)
    table: list[list[str]] = field(default_factory=list)  # first row = header
    notes: list[str] = field(default_factory=list)  # slide notes (pptx only)
    level: int = 1  # heading level, 1 or 2 (docx, md)
    sheet: str | None = None  # xlsx sheet name
    mentions: list[Mention] = field(default_factory=list)
    pii: list[Pii] = field(default_factory=list)
    kus: list[KnowledgeUnit] = field(default_factory=list)

    def body_words(self) -> int:
        """Words of body text: everything but the heading."""
        cells = [cell for row in self.table for cell in row]
        return sum(len(text.split()) for text in (*self.paragraphs, *cells, *self.notes))


@dataclass
class Metadata:
    """Embedded Office/PDF properties. ``None`` leaves a property out."""

    title: str | None = None
    author: str | None = None
    last_modified_by: str | None = None
    created: str | None = None  # YYYY-MM-DDTHH:MM:SSZ
    modified: str | None = None
    application: str | None = None
    company: str | None = None
    custom: dict[str, str] = field(default_factory=dict)  # e.g. MSIP_Label_* (OOXML only)


@dataclass
class EmailHeaders:
    sender: str  # "Name <address>"
    to: list[str]
    cc: list[str]
    subject: str
    date: str  # RFC 5322
    message_id: str


# --- Corpus plan --------------------------------------------------------------


@dataclass
class DocSpec:
    key: str  # stable internal reference used by relations, bundles and questions
    path: str  # POSIX, NFC, relative to the tree
    format: str
    template: str
    type: str  # profile document type id
    generic_type: str
    language: str | None
    category: str
    date: str | None
    title: str
    authors: list[str]
    value_class: str  # reference | useful | contextual | no_value
    fs_mtime: str
    units: list[Unit] = field(default_factory=list)
    metadata: Metadata = field(default_factory=Metadata)
    metadata_wrong: list[str] = field(default_factory=list)  # names of the wrong properties
    sensitivity: str | None = None
    email: EmailHeaders | None = None
    image_seed: str = ""  # png only
    expected_failure: str | None = None  # None | encrypted | corrupt
    raw: bytes | None = None  # frozen bytes written as they are (protected/corrupt files)
    copy_of: str | None = None  # key of the exact-duplicate source; its KUs are not repeated


@dataclass
class Relation:
    kind: str
    source: str  # document key; by convention the newer document
    target: str


@dataclass
class Bundle:
    id: str
    members: list[tuple[str, str]]  # (document key, role)


@dataclass
class Contradiction:
    ku_a: str
    ku_b: str
    concept: str


@dataclass
class Question:
    q: str
    answer: str
    kus: list[str]  # ids of the KUs that answer it
    superseded_kus: list[str] = field(default_factory=list)


@dataclass
class PlanCheckCase:
    target: str  # a path a plan could propose
    violations: list[str]


@dataclass
class ClutterFile:
    """A file of a messy tree that is not a document (Thumbs.db, an Office lock file, ...)."""

    path: str
    kind: str  # system_file | lock_file
    data: bytes
    fs_mtime: str


@dataclass
class Plan:
    corpus: str
    size: str
    seed: int
    world: World
    docs: list[DocSpec]
    total: int = 0  # documents the finished corpus must hold
    relations: list[Relation] = field(default_factory=list)
    bundles: list[Bundle] = field(default_factory=list)
    contradictions: list[Contradiction] = field(default_factory=list)
    questions: list[Question] = field(default_factory=list)
    empty_dirs: list[str] = field(default_factory=list)
    plan_check_cases: list[PlanCheckCase] = field(default_factory=list)
    phenomena_summary: dict[str, int] = field(default_factory=dict)
    clutter: list[ClutterFile] = field(default_factory=list)
    claimed: set[str] = field(default_factory=set)  # keys a phenomenon already works on

    def doc(self, key: str) -> DocSpec:
        return next(d for d in self.docs if d.key == key)
