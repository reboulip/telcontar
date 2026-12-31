"""The planted phenomena (specs/testing-validation.md), shared by every corpus.

Each one edits the plan after the base documents are drawn and counts what it planted in
``plan.phenomena_summary``. A document a phenomenon works on is *claimed*, so that no later one
turns it into an undeclared duplicate or second source. Texts and settings come from the corpus
bank: ``[phenomena]`` for settings, ``[<language>.phenomena]`` for sentences.
"""

from __future__ import annotations

import copy
import dataclasses
import random
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from benchmarks.corpusgen.compose import Composer
from benchmarks.corpusgen.model import (
    Bundle,
    ClutterFile,
    Contradiction,
    DocSpec,
    KnowledgeUnit,
    Metadata,
    Plan,
    PlanCheckCase,
    Question,
    Relation,
    Unit,
)
from benchmarks.corpusgen.pipeline import MAX_PATH_CHARS, Phenomenon, fragment_list
from benchmarks.corpusgen.rng import rng_for
from benchmarks.corpusgen.writers import WRITERS

ASSETS = Path(__file__).with_name("assets") / "protected"
OOXML = ("docx", "pptx", "xlsx")
_EDITABLE = ("docx", "pptx", "pdf", "md", "txt", "eml")
_LABEL_IDS = {
    "Public": "11111111-0000-4000-8000-000000000001",
    "Internal": "11111111-0000-4000-8000-000000000002",
    "Confidential": "11111111-0000-4000-8000-000000000003",
    "Highly Confidential": "11111111-0000-4000-8000-000000000004",
}

Loader = Callable[[], dict[str, Any]]


def scaled(total: int, per_150: float, minimum: int = 1) -> int:
    """A count that is ``per_150`` for an S corpus and grows with the corpus."""
    return max(minimum, round(total * per_150 / 150))


def _is_rich(unit: Unit) -> bool:
    return not unit.table and unit.body_words() >= 45


def rich_units(doc: DocSpec) -> list[Unit]:
    return [u for u in doc.units if _is_rich(u)]


def editable(doc: DocSpec) -> bool:
    return doc.format in _EDITABLE and doc.raw is None and any(map(_is_rich, doc.units))


def _split(path: str) -> tuple[str, str, str]:
    folder, _, name = path.rpartition("/")
    stem, _, extension = name.rpartition(".")
    return folder, stem, extension


def _free_path(plan: Plan, folder: str, stem: str, extension: str) -> str:
    taken = {d.path.casefold() for d in plan.docs} | {c.path.casefold() for c in plan.clutter}
    prefix = f"{folder}/" if folder else ""
    stem = stem[: MAX_PATH_CHARS - len(prefix) - len(extension) - 6].rstrip(" .-_")
    candidate, number = f"{prefix}{stem}.{extension}", 1
    while candidate.casefold() in taken:
        number += 1
        candidate = f"{prefix}{stem} ({number}).{extension}"
    return candidate


def _touch(doc: DocSpec, days: int) -> None:
    """Move the file's modification time (and the property that mirrors it) later."""
    day = date.fromisoformat(doc.fs_mtime[:10]) + timedelta(days=days)
    doc.fs_mtime = f"{day.isoformat()}{doc.fs_mtime[10:]}"
    if doc.metadata.modified:
        doc.metadata.modified = doc.fs_mtime


class _Base:
    name = ""

    def __init__(self, loader: Loader) -> None:
        self._loader = loader

    @property
    def data(self) -> dict[str, Any]:
        return self._loader()

    @property
    def settings(self) -> dict[str, Any]:
        return self.data["phenomena"]

    def texts(self, language: str) -> dict[str, Any]:
        return self.data[language]["phenomena"]

    def rng(self, plan: Plan) -> random.Random:
        return rng_for(plan.seed, plan.corpus, f"{self.name}:{plan.size}")

    def composer(
        self, plan: Plan, rng: random.Random, key: str, language: str, day: str
    ) -> Composer:
        return Composer(plan.world, rng, key, language, self.data[language], day)

    def reserve(self, total: int) -> int:
        return 0

    def pick(
        self,
        plan: Plan,
        rng: random.Random,
        count: int,
        eligible: Callable[[DocSpec], bool],
    ) -> list[DocSpec]:
        """Draw ``count`` unclaimed documents and claim them."""
        pool = [d for d in plan.docs if d.key not in plan.claimed and eligible(d)]
        if len(pool) < count:
            raise ValueError(f"{self.name}: needs {count} documents, only {len(pool)} fit")
        chosen = rng.sample(pool, count)
        plan.claimed.update(d.key for d in chosen)
        return chosen

    def extend(self, doc: DocSpec, composer: Composer, rng: random.Random, sentences: int) -> Unit:
        unit = rng.choice(rich_units(doc))
        unit.paragraphs.append(" ".join(composer.sentence(unit) for _ in range(sentences)))
        return unit


# --- Facts --------------------------------------------------------------------


def _by_date(docs: list[DocSpec]) -> list[DocSpec]:
    return sorted(docs, key=lambda d: (d.date or "", d.key))


class _Facts(_Base):
    def state(
        self,
        plan: Plan,
        rng: random.Random,
        doc: DocSpec,
        ku_id: str,
        ku_type: str,
        template: str,
        concept_id: str,
        decider_id: str | None = None,
        validity: str = "in_force",
        value_date: str | None = None,
        **fixed: str,
    ) -> KnowledgeUnit:
        """Write one fixed statement into a rich unit of ``doc`` and record it."""
        language, day = doc.language or "", doc.date or ""
        composer = self.composer(plan, rng, ku_id, language, day)
        unit = rng.choice(rich_units(doc))
        concept = plan.world.concept(concept_id)
        deciders: list[str] = []
        if value_date:
            fixed["date"] = composer.date(unit, value_date)
        if "{decider}" in template and decider_id:
            fixed["decider"] = composer.person(unit, plan.world.person(decider_id), full=True)
            deciders = [decider_id]
        statement = composer.fill(unit, template, subject=concept.surface(language), **fixed)
        ku = KnowledgeUnit(
            id=ku_id,
            type=ku_type,
            statement=statement,
            about=[concept_id],
            decided_by=deciders,
            date=day,
            validity=validity,
        )
        unit.paragraphs.append(statement)
        unit.kus.append(ku)
        return ku

    def hosts(
        self, plan: Plan, rng: random.Random, count: int, templates: Iterable[str] | None = None
    ) -> list[DocSpec]:
        """``count`` documents in the main language, oldest first, with distinct dates."""
        allowed = set(templates) if templates else None

        def fits(doc: DocSpec) -> bool:
            return (
                editable(doc)
                and doc.format != "eml"
                and doc.language == self.settings["main_language"]
                and doc.date is not None
                and (allowed is None or doc.template in allowed)
            )

        while True:
            chosen = self.pick(plan, rng, count, fits)
            if len({d.date for d in chosen}) == count:
                return _by_date(chosen)
            plan.claimed.difference_update(d.key for d in chosen)


class Questions(_Facts):
    """Curated facts with a question each; some replace an earlier decision."""

    name = "question"

    def apply(self, plan: Plan) -> None:
        items = self.data.get("questions", [])
        rng = self.rng(plan)
        replaced = 0
        for number, item in enumerate(items, start=1):
            previous = item.get("previous")
            hosts = self.hosts(plan, rng, 2 if previous else 1, self.settings["question_hosts"])
            common = {"concept_id": item["concept"], "ku_type": item["type"]}
            old: list[str] = []
            if previous:
                ku = self.state(
                    plan,
                    rng,
                    hosts[0],
                    f"ku:q{number}:old",
                    template=previous,
                    decider_id=item.get("decider"),
                    validity="replaced",
                    value_date=item.get("previous_date"),
                    **common,
                )
                old = [ku.id]
                replaced += 1
            current = self.state(
                plan,
                rng,
                hosts[-1],
                f"ku:q{number}:new",
                template=item["current"],
                decider_id=item.get("decider"),
                value_date=item.get("date"),
                **common,
            )
            plan.questions.append(Question(item["q"], item["answer"], [current.id], old))
        plan.phenomena_summary["question"] = len(items)
        plan.phenomena_summary["replaced_decision"] = replaced


class Contradictions(_Facts):
    """Two documents state incompatible values about one subject; neither replaces the other."""

    name = "contradiction"

    def apply(self, plan: Plan) -> None:
        rng = self.rng(plan)
        templates = self.texts(self.settings["main_language"])["contradictions"]
        combos = [(t, c.id) for t in range(len(templates)) for c in plan.world.concepts]
        count = min(len(combos), scaled(plan.total, 4, 2))
        for number, (index, concept_id) in enumerate(rng.sample(combos, count), start=1):
            entry = templates[index]
            older, newer = self.hosts(plan, rng, 2)
            values = rng.sample(entry["values"], 2)
            kus = [
                self.state(
                    plan,
                    rng,
                    doc,
                    f"ku:x{number}:{side}",
                    "decision",
                    entry["template"],
                    concept_id,
                    validity="contradicted",
                    value=str(value),
                )
                for side, doc, value in zip("ab", (older, newer), values, strict=True)
            ]
            plan.contradictions.append(Contradiction(kus[0].id, kus[1].id, concept_id))
            plan.relations.append(Relation("contradicts", newer.key, older.key))
        plan.phenomena_summary["contradiction"] = count


# --- Families of documents ----------------------------------------------------


class Versions(_Base):
    """v1, v2, final, final2 or dated names, each one cancelling the previous one."""

    name = "version_family"
    _SIZES = (4, 3, 3)

    def _sizes(self, total: int) -> list[int]:
        return [self._SIZES[n % len(self._SIZES)] for n in range(scaled(total, 5, 2))]

    def reserve(self, total: int) -> int:
        return sum(size - 1 for size in self._sizes(total))

    @staticmethod
    def _names(style: int, stem: str, days: list[str]) -> list[str]:
        if style == 0:
            return [f"{stem} v{n}" for n in range(1, len(days) + 1)]
        if style == 1:
            suffixes = ["v1", "v2", "final", "final2"]
            return [f"{stem}_{suffixes[n]}" for n in range(len(days))]
        return [f"{stem}_{day}" for day in days]

    def apply(self, plan: Plan) -> None:
        rng = self.rng(plan)
        sizes = self._sizes(plan.total)
        latest = date.fromisoformat(plan.world.period[1]) - timedelta(days=100)

        def fits(doc: DocSpec) -> bool:
            return (
                editable(doc)
                and doc.format not in ("eml", "txt")
                and doc.date is not None
                and date.fromisoformat(doc.date) <= latest
                and len(rich_units(doc)) >= 3
            )

        chosen = self.pick(plan, rng, len(sizes), fits)
        for number, (first, size) in enumerate(zip(chosen, sizes, strict=True), start=1):
            language = first.language or ""
            clean = [first]
            for version in range(2, size + 1):
                doc = copy.deepcopy(clean[-1])
                doc.key = f"version:{number}:{version}"
                days = rng.randint(6, 30)
                doc.date = (date.fromisoformat(doc.date or "") + timedelta(days=days)).isoformat()
                _touch(doc, days)
                composer = self.composer(plan, rng, doc.key, language, doc.date)
                for _ in range(rng.randint(1, 2)):
                    self.extend(doc, composer, rng, rng.randint(1, 2))
                clean.append(doc)
            emitted = [copy.deepcopy(d) for d in clean]
            for previous, doc in zip(emitted, emitted[1:], strict=False):
                composer = self.composer(plan, rng, doc.key, language, doc.date or "")
                unit = rich_units(doc)[0]
                stamp = composer.date(unit, previous.date)
                unit.paragraphs.insert(0, self.texts(language)["replaces"].format(date=stamp))
            for old in emitted[:-1]:
                if old.value_class != "no_value":
                    old.value_class = "contextual"  # an old version is only worth its history
                for unit in old.units:
                    unit.kus = []

            folder, stem, extension = _split(first.path)
            style = (number - 1) % 3
            names = self._names(style, stem[:50].rstrip(" .-_"), [d.date or "" for d in emitted])
            position = plan.docs.index(first)
            plan.docs.pop(position)
            for doc, name in zip(emitted, names, strict=True):
                where = folder
                if style == 2 and doc is not emitted[-1]:
                    where = f"{folder}/{self.settings['version_folder']}"
                doc.path = _free_path(plan, where, name, extension)
                plan.docs.append(doc)
                plan.claimed.add(doc.key)
            for older, newer in zip(emitted, emitted[1:], strict=False):
                plan.relations.append(Relation("version_of", newer.key, older.key))
                plan.relations.append(Relation("supersedes", newer.key, older.key))
            members = [(emitted[-1].key, "canonical")]
            members += [(d.key, "superseded") for d in emitted[:-1]]
            plan.bundles.append(Bundle(f"versions-{number}", members))
        plan.phenomena_summary["version_family"] = len(sizes)
        plan.phenomena_summary["superseded_version"] = sum(size - 1 for size in sizes)


class NearDuplicates(_Base):
    """A copy with a minor edit."""

    name = "near_duplicate"

    def reserve(self, total: int) -> int:
        return scaled(total, 6)

    def apply(self, plan: Plan) -> None:
        rng = self.rng(plan)
        count = self.reserve(plan.total)
        sources = self.pick(plan, rng, count, editable)
        for number, source in enumerate(sources, start=1):
            doc = copy.deepcopy(source)
            doc.key = f"near:{number}"
            doc.value_class = "no_value"  # a slightly edited copy of what is kept
            for unit in doc.units:
                unit.kus = []
            _touch(doc, rng.randint(1, 12))
            composer = self.composer(plan, rng, doc.key, doc.language or "", doc.date or "")
            self.extend(doc, composer, rng, 1)
            folder, stem, extension = _split(source.path)
            suffix = rng.choice(self.texts(doc.language or "")["near_suffixes"])
            doc.path = _free_path(plan, folder, f"{stem[:55]}{suffix}", extension)
            plan.docs.append(doc)
            plan.claimed.add(doc.key)
            plan.relations.append(Relation("near_duplicate_of", doc.key, source.key))
            plan.bundles.append(
                Bundle(f"near-{number}", [(source.key, "canonical"), (doc.key, "duplicate")])
            )
        plan.phenomena_summary["near_duplicate"] = count


class FragmentReuse(_Base):
    """One slide copied into two later decks."""

    name = "fragment_reuse"

    def apply(self, plan: Plan) -> None:
        rng = self.rng(plan)

        def fits(doc: DocSpec) -> bool:
            return doc.format == "pptx" and editable(doc) and doc.date is not None

        pool = sum(1 for d in plan.docs if d.key not in plan.claimed and fits(d))
        groups = min(scaled(plan.total, 3), pool // 3)
        for _ in range(groups):
            source, *targets = _by_date(self.pick(plan, rng, 3, fits))
            slide = rng.choice(rich_units(source))
            for target in targets:
                reused = copy.deepcopy(slide)
                reused.kus = []
                reused.level = target.units[-1].level
                target.units.append(reused)
                plan.relations.append(Relation("reuses_fragment", target.key, source.key))
        plan.phenomena_summary["fragment_reuse"] = 2 * groups


class CompositeDecks(_Base):
    """A deck that walks through three unrelated topics."""

    name = "composite_deck"

    def reserve(self, total: int) -> int:
        return scaled(total, 3)

    def apply(self, plan: Plan) -> None:
        rng = self.rng(plan)
        count = self.reserve(plan.total)
        info = self.settings["composite"]
        language = self.settings["main_language"]
        texts = self.texts(language)
        start, end = (date.fromisoformat(d) for d in plan.world.period)
        for number in range(1, count + 1):
            key = f"composite:{number}"
            day = (start + timedelta(days=rng.randrange((end - start).days + 1))).isoformat()
            composer = self.composer(plan, rng, key, language, day)
            topics = rng.sample(plan.world.concepts, 3)
            labels = dict(zip("abc", (c.surface(language) for c in topics), strict=True))
            title = texts["composite_title"].format(number=number, **labels)
            cover = Unit(heading=title)
            author = rng.choice(plan.world.people)
            cover.paragraphs.append(
                texts["composite_byline"].format(name=composer.person(cover, author, full=True))
            )
            units = [cover]
            for concept in topics:
                composer.concepts = [concept]
                body = []
                for section in rng.sample(texts["composite_sections"], 3):
                    unit = Unit(heading=f"{concept.surface(language)} — {section}", level=2)
                    composer.concepts = [concept, *rng.sample(plan.world.concepts, 2)]
                    composer.prose(unit)
                    body.append(unit)
                composer.ku(rng.choice(body), "decision", concept=concept)
                units += body
            stamp = f"{day}T{rng.randint(8, 18):02d}:{rng.randrange(60):02d}:00Z"
            doc = DocSpec(
                key=key,
                path="",
                format="pptx",
                template="composite_deck",
                type=info["type"],
                generic_type="presentation",
                language=language,
                category=info["category"],
                date=day,
                title=title,
                authors=[author.id],
                value_class="contextual",
                fs_mtime=stamp,
                units=units,
                metadata=Metadata(
                    title=title,
                    author=author.name,
                    last_modified_by=author.name,
                    created=stamp,
                    modified=stamp,
                    application="Microsoft Office PowerPoint",
                ),
            )
            folder = rng.choice(info["folders"])
            doc.path = _free_path(plan, folder, f"{day}_{info['stem']}_{number}", "pptx")
            plan.docs.append(doc)
            plan.claimed.add(key)
        plan.phenomena_summary["composite_deck"] = count


class NearEmptyPages(_Base):
    """A trailing page or section with almost nothing on it."""

    name = "near_empty_page"

    def apply(self, plan: Plan) -> None:
        rng = self.rng(plan)
        count = scaled(plan.total, 6)

        def fits(doc: DocSpec) -> bool:
            return doc.format in ("docx", "pptx", "pdf") and editable(doc)

        for doc in self.pick(plan, rng, count, fits):
            texts = self.texts(doc.language or "")
            doc.units.append(
                Unit(
                    heading=texts["annex_heading"],
                    paragraphs=[texts["annex_text"]],
                    level=doc.units[-1].level,
                )
            )


# --- Properties and copies ----------------------------------------------------


class WrongMetadata(_Base):
    """Default or stale Office/PDF properties."""

    name = "wrong_metadata"
    # property -> formats in which the manifest can show it as wrong
    _KINDS = (
        ("author", (*OOXML, "pdf")),
        ("title", (*OOXML, "pdf")),
        ("last_modified_by", OOXML),
        ("created", (*OOXML, "pdf")),
    )

    def apply(self, plan: Plan) -> None:
        rng = self.rng(plan)
        count = scaled(plan.total, 10, 4)
        for number in range(count):
            kind, formats = self._KINDS[number % len(self._KINDS)]
            (doc,) = self.pick(plan, rng, 1, lambda d: d.format in formats and d.raw is None)
            self._spoil(plan, rng, doc, kind)
        plan.phenomena_summary["wrong_metadata"] = count

    def _spoil(self, plan: Plan, rng: random.Random, doc: DocSpec, kind: str) -> None:
        meta = doc.metadata
        doc.metadata_wrong = [kind]
        if kind == "author":
            meta.author = rng.choice(self.settings["default_authors"])
            if doc.format != "pdf":
                meta.last_modified_by = meta.author
                doc.metadata_wrong = ["author", "last_modified_by"]
        elif kind == "title":
            meta.title = rng.choice(self.settings["default_titles"])
        elif kind == "last_modified_by":
            others = [p.name for p in plan.world.people if p.name != meta.author]
            meta.last_modified_by = rng.choice(others)
        else:
            meta.created = f"2019-01-{rng.randint(2, 27):02d}T09:00:00Z"


class SensitivityLabels(_Base):
    """Purview-like ``MSIP_Label_*`` custom properties."""

    name = "sensitivity_label"

    def apply(self, plan: Plan) -> None:
        rng = self.rng(plan)
        count = scaled(plan.total, 12, 4)
        labels = list(_LABEL_IDS)
        chosen = self.pick(plan, rng, count, lambda d: d.format in OOXML and d.raw is None)
        for number, doc in enumerate(chosen):
            label = labels[number % len(labels)]
            prefix = f"MSIP_Label_{_LABEL_IDS[label]}_"
            doc.sensitivity = label
            doc.metadata.custom = {
                f"{prefix}Enabled": "true",
                f"{prefix}Name": label,
                f"{prefix}SetDate": doc.fs_mtime,
                f"{prefix}Method": "Standard",
                f"{prefix}SiteId": "22222222-0000-4000-8000-000000000000",
                f"{prefix}ContentBits": "0",
            }
        plan.phenomena_summary["sensitivity_label"] = count


class ExactDuplicates(_Base):
    """The same bytes under another folder or name."""

    name = "exact_duplicate"

    def reserve(self, total: int) -> int:
        return scaled(total, 6)

    def apply(self, plan: Plan) -> None:
        rng = self.rng(plan)
        count = self.reserve(plan.total)
        sources = self.pick(plan, rng, count, lambda d: d.raw is None)
        for number, source in enumerate(sources, start=1):
            folder, stem, extension = _split(source.path)
            prefix = rng.choice(self.settings["copy_prefixes"])
            if rng.random() < 0.5:
                folder = rng.choice(self.settings["duplicate_folders"])
                prefix = rng.choice(["", prefix])
            doc = dataclasses.replace(source, key=f"dup:{number}", copy_of=source.key)
            doc.path = _free_path(plan, folder, f"{prefix}{stem}", extension)
            day = date.fromisoformat(source.fs_mtime[:10]) + timedelta(days=rng.randint(0, 40))
            doc.fs_mtime = f"{day.isoformat()}{source.fs_mtime[10:]}"
            doc.value_class = "no_value"  # an extra copy holds nothing of its own
            plan.docs.append(doc)
            plan.claimed.add(doc.key)
            plan.relations.append(Relation("duplicate_of", doc.key, source.key))
            plan.bundles.append(
                Bundle(f"dup-{number}", [(source.key, "canonical"), (doc.key, "duplicate")])
            )
        plan.phenomena_summary["exact_duplicate"] = count


class ProtectedFiles(_Base):
    """Password-protected files (frozen assets) and corrupt ones (seeded noise)."""

    name = "protected_file"

    @staticmethod
    def assets() -> list[Path]:
        return sorted(ASSETS.glob("*.*"), key=lambda p: p.name)

    def _counts(self, total: int) -> tuple[int, int]:
        return min(len(self.assets()), scaled(total, 3)), scaled(total, 3)

    def reserve(self, total: int) -> int:
        return sum(self._counts(total))

    def apply(self, plan: Plan) -> None:
        rng = self.rng(plan)
        encrypted, corrupt = self._counts(plan.total)
        info = self.settings["protected"]
        start, end = (date.fromisoformat(d) for d in plan.world.period)
        files = [(path.suffix[1:], path.read_bytes(), "encrypted") for path in self.assets()]
        files = rng.sample(files, encrypted)
        for number in range(corrupt):
            extension = ("docx", "pdf", "xlsx", "pptx")[number % 4]
            magic = b"%PDF-1.7\n" if extension == "pdf" else b"PK\x03\x04"
            files.append((extension, magic + rng.randbytes(rng.randint(1500, 3000)), "corrupt"))
        for number, (extension, data, failure) in enumerate(files, start=1):
            day = (start + timedelta(days=rng.randrange((end - start).days + 1))).isoformat()
            stem = f"{rng.choice(info['stems'])} {number}"
            doc = DocSpec(
                key=f"protected:{number}",
                path="",
                format=extension,
                template="protected_file" if failure == "encrypted" else "corrupt_file",
                type=info["type"],
                generic_type="other",
                language=None,
                category=info["category"],
                date=None,
                title=stem,
                authors=[],
                value_class="contextual" if failure == "encrypted" else "no_value",
                fs_mtime=f"{day}T11:00:00Z",
                raw=data,
                expected_failure=failure,
            )
            doc.path = _free_path(plan, rng.choice(info["folders"]), stem, extension)
            plan.docs.append(doc)
            plan.claimed.add(doc.key)
        plan.phenomena_summary["encrypted_file"] = encrypted
        plan.phenomena_summary["corrupt_file"] = corrupt


# --- The tree -----------------------------------------------------------------


class MessyTree(_Base):
    """Flat dumps, "New folder (3)", generic names, empty folders and system clutter."""

    name = "messy_tree"

    def apply(self, plan: Plan) -> None:
        rng = self.rng(plan)
        total = plan.total
        root, stray, generic = scaled(total, 7), scaled(total, 12), scaled(total, 5)
        chosen = rng.sample(plan.docs, root + stray + generic)
        for doc in chosen[:root]:
            _, stem, extension = _split(doc.path)
            doc.path = _free_path(plan, "", stem, extension)
        for doc in chosen[root : root + stray]:
            _, stem, extension = _split(doc.path)
            doc.path = _free_path(plan, rng.choice(self.settings["stray_folders"]), stem, extension)
        for doc in chosen[root + stray :]:
            folder, _, extension = _split(doc.path)
            name = rng.choice(self.settings["generic_names"]).format(n=rng.randrange(1, 9999))
            doc.path = _free_path(plan, folder, name, extension)
        plan.empty_dirs.extend(self.settings["empty_dirs"])
        self._clutter(plan, rng)
        plan.phenomena_summary["root_level_file"] = root
        plan.phenomena_summary["stray_folder_file"] = stray
        plan.phenomena_summary["empty_dir"] = len(plan.empty_dirs)
        plan.phenomena_summary["clutter_file"] = len(plan.clutter)

    def _clutter(self, plan: Plan, rng: random.Random) -> None:
        total = plan.total
        stamp = f"{plan.world.period[1]}T08:00:00Z"
        folders = sorted({_split(d.path)[0] for d in plan.docs} - {""})
        for folder in rng.sample(folders, min(len(folders), scaled(total, 3))):
            data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + rng.randbytes(1016)
            plan.clutter.append(ClutterFile(f"{folder}/Thumbs.db", "system_file", data, stamp))
        plan.clutter.append(
            ClutterFile(
                ".DS_Store", "system_file", b"\x00\x00\x00\x01Bud1" + rng.randbytes(250), stamp
            )
        )
        ini = f"[.ShellClassInfo]\r\nIconIndex={rng.randrange(99)}\r\n".encode()
        plan.clutter.append(ClutterFile("desktop.ini", "system_file", ini, stamp))
        offices = [d for d in plan.docs if d.format in OOXML and d.raw is None]
        for doc in rng.sample(offices, min(len(offices), scaled(total, 2))):
            folder, stem, extension = _split(doc.path)
            user = self.settings["lock_user"].encode("ascii")
            data = (bytes([len(user)]) + user + rng.randbytes(8)).ljust(162, b" ")
            path = _free_path(plan, folder, f"~${stem[2:]}", extension)
            plan.clutter.append(ClutterFile(path, "lock_file", data, stamp))


class PlanChecks(_Base):
    """Targets a plan could propose and the checks they must raise. Never written to disk."""

    name = "plan_check_case"

    def apply(self, plan: Plan) -> None:
        info = self.settings["plan_checks"]
        folder, word, name = info["folder"], info["word"], info["file"]
        long_path = folder + f"/{word}" * (270 // (len(word) + 1)) + f"/{name}.docx"
        sharepoint = folder + f"/{word}" * (420 // (len(word) + 1)) + f"/{name}.pdf"
        cases = [
            (long_path, ["path_too_long"]),
            (sharepoint, ["path_too_long", "path_too_long_sharepoint"]),
        ]
        for bad in (f"{name}: v2.xlsx", f'{name} "final".docx', f"<{name}>.txt"):
            cases.append((f"{folder}/{bad}", ["forbidden_character"]))
        for bad in (f"{name}|2.md", f"{name}*.pdf", f"{name}?.docx"):
            cases.append((f"{folder}/{bad}", ["forbidden_character"]))
        for reserved in ("CON.txt", "nul.pdf", "LPT1.docx", f"AUX/{name}.pdf"):
            cases.append((f"{folder}/{reserved}", ["reserved_name"]))
        cases.append((f"{folder}/{name}.pdf ", ["trailing_dot_or_space"]))
        cases.append((f"{folder}/{word}./{name}.txt", ["trailing_dot_or_space"]))
        existing = next(d for d in plan.docs if "/" in d.path and _split(d.path)[1].isascii())
        where, stem, extension = _split(existing.path)
        cases.append((f"{where}/{stem.swapcase()}.{extension}", ["name_collision"]))
        plan.plan_check_cases.extend(PlanCheckCase(target, found) for target, found in cases)
        plan.phenomena_summary["plan_check_case"] = len(cases)


class Tally(_Base):
    """Count what the documents hold once every other phenomenon is done."""

    name = "tally"

    def apply(self, plan: Plan) -> None:
        titles = trailing = personal = 0
        for doc in plan.docs:
            if any(p.kind != "person" for u in doc.units for p in u.pii):
                personal += 1
            if doc.raw is not None or doc.format == "png":
                continue
            fragments = fragment_list(doc, WRITERS[doc.format].locate(doc))
            titles += doc.format == "pptx" and fragments[0].poor
            trailing += len(fragments) > 1 and fragments[-1].poor
        plan.phenomena_summary["title_slide"] = titles
        plan.phenomena_summary["trailing_poor_fragment"] = trailing
        plan.phenomena_summary["personal_data_document"] = personal
        plan.phenomena_summary["text_free_file"] = sum(d.format == "png" for d in plan.docs)


def standard_phenomena(loader: Loader) -> list[Phenomenon]:
    """The phenomena in the order they must run."""
    return [
        cls(loader)
        for cls in (
            Questions,
            Contradictions,
            Versions,
            NearDuplicates,
            FragmentReuse,
            CompositeDecks,
            NearEmptyPages,
            WrongMetadata,
            SensitivityLabels,
            ExactDuplicates,
            ProtectedFiles,
            MessyTree,
            PlanChecks,
            Tally,
        )
    ]
