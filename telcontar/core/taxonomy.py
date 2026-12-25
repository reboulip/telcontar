"""The taxonomy of a base: versioned YAML files ``.tct/taxonomy/taxonomy-v<N>.yaml``.

A draft is rewritten in place. A validated or applied version is frozen: a change of it makes the
next version (``based_on``). Only a person validates; only a plan apply marks a version applied;
a status never goes back. A file that does not parse is skipped and reported, never repaired.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any, Literal

import yaml
from pathvalidate import ValidationError as NameError_
from pathvalidate import validate_filename
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from telcontar.core import yamlfile
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.naming import placeholders
from telcontar.core.plans.fsops import move_no_clobber
from telcontar.core.repository.jsonl import write_atomic
from telcontar.core.repository.layout import TCT_DIR, Layout
from telcontar.core.safety.collisions import collision_key

Status = Literal["draft", "validated", "applied"]
MAX_CATEGORIES = 500
_FILE = re.compile(r"taxonomy-v([1-9]\d*)\.yaml")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Match(_Strict):
    """A stage 1 rule, as case-folded globs: AND across the keys, OR within one key. A name
    pattern without ``*``, ``?`` or ``[`` matches a name that contains it (``paie``)."""

    folders: list[str] = Field(default_factory=list, max_length=50)
    names: list[str] = Field(default_factory=list, max_length=50)
    extensions: list[str] = Field(default_factory=list, max_length=50)
    types: list[str] = Field(default_factory=list, max_length=50)


class Unless(_Strict):
    """An exception of a category's intent: these documents go elsewhere."""

    when: str = Field(min_length=1, max_length=300, description="The exception, in plain words.")
    to: str | None = Field(
        default=None, description="The category id they go to; none: they stay undecided."
    )
    match: Match | None = Field(default=None, description="The rule that finds them.")


class Category(_Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64, description="Stable slug.")
    name: str = Field(min_length=1, max_length=120)
    folder: str | None = Field(default=None, description="Folder name; the name if absent.")
    parent: str | None = None
    definition: str = Field(
        default="", max_length=1000, description="The intent: what this category receives."
    )
    why: str = Field(default="", max_length=500, description="Why these documents go here.")
    include: list[str] = Field(default_factory=list, max_length=20)
    exclude: list[str] = Field(default_factory=list, max_length=20)
    examples: list[str] = Field(default_factory=list, max_length=10, description="Document ids.")
    estimated_count: int | None = Field(default=None, ge=0)
    match: Match | list[Match] | None = Field(
        default=None, description="One rule, or several: a document that meets any of them."
    )
    unless: list[Unless] = Field(default_factory=list, max_length=20)
    status: Literal["proposed", "validated"] = "proposed"

    @property
    def folder_name(self) -> str:
        return self.folder or self.name

    @property
    def rules(self) -> list[Match]:
        if self.match is None:
            return []
        return self.match if isinstance(self.match, list) else [self.match]


class Conventions(_Strict):
    naming: str | None = Field(default=None, max_length=300)
    max_depth: int = Field(default=3, ge=1, le=6)
    notes: str = Field(default="", max_length=2000)


class TaxonomyBody(_Strict):
    """What a caller writes; the header (version, status, dates) is the server's."""

    physical: bool = Field(default=True, description="False: categories without folders.")
    root: str = Field(default="", description="Base-relative folder that holds the tree.")
    conventions: Conventions = Field(default_factory=Conventions)
    categories: list[Category] = Field(min_length=1, max_length=MAX_CATEGORIES)

    @model_validator(mode="after")
    def _consistent(self) -> TaxonomyBody:
        by_id = {c.id: c for c in self.categories}
        if len(by_id) != len(self.categories):
            raise ValueError("category ids must be unique")
        if self.root:
            parts = PurePosixPath(self.root).parts
            if self.root.startswith("/") or "\\" in self.root or ".." in parts or TCT_DIR in parts:
                raise ValueError("root must be a folder inside the base, with / separators")
        if self.conventions.naming:
            placeholders(self.conventions.naming)
        siblings: set[tuple[str | None, str]] = set()
        for category in self.categories:
            chain = [category.id]
            parent = category.parent
            while parent is not None:
                if parent not in by_id:
                    raise ValueError(f"{chain[-1]}: parent {parent!r} is not a category")
                if parent in chain:
                    raise ValueError(f"{category.id}: its parents form a cycle")
                chain.append(parent)
                parent = by_id[parent].parent
            if len(chain) > self.conventions.max_depth:
                raise ValueError(f"{category.id}: deeper than {self.conventions.max_depth} levels")
            for exception in category.unless:
                if exception.to is not None and exception.to not in by_id:
                    raise ValueError(f"{category.id}: unless goes to {exception.to!r}, no category")
            _check_folder(category.folder_name)
            key = (category.parent, collision_key(category.folder_name))
            if key in siblings:
                raise ValueError(f"{category.id}: a sibling has the same folder name")
            siblings.add(key)
        return self


class Taxonomy(TaxonomyBody):
    schema_: Literal[1] = Field(default=1, alias="schema")
    version: int = Field(ge=1)
    status: Status = "draft"
    based_on: int | None = None
    profile: str = ""
    template: str | None = None
    created_at: str = ""
    created_by: str = ""
    updated_at: str = ""
    updated_by: str = ""
    validated_at: str | None = None
    validated_by: str | None = None
    applied_by: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    def body(self) -> TaxonomyBody:
        return TaxonomyBody.model_validate(
            {name: getattr(self, name) for name in TaxonomyBody.model_fields}
        )

    def paths(self) -> dict[str, str]:
        """``{category id: base-relative POSIX folder}``."""
        by_id = {c.id: c for c in self.categories}

        def path(category: Category) -> str:
            above = path(by_id[category.parent]) if category.parent else self.root.strip("/")
            return f"{above}/{category.folder_name}" if above else category.folder_name

        return {c.id: path(c) for c in self.categories}


def _check_folder(name: str) -> None:
    if name.endswith((".", " ")):
        raise ValueError(f"{name!r} ends with a dot or a space: Windows drops it")
    if collision_key(name) == TCT_DIR:
        raise ValueError(f"{name!r} is reserved")
    try:
        validate_filename(name, platform="universal")
    except NameError_:
        raise ValueError(f"{name!r} is not a valid folder name everywhere") from None


def _path(layout: Layout, version: int) -> Any:
    return layout.taxonomy / f"taxonomy-v{version}.yaml"


def load_all(layout: Layout) -> tuple[dict[int, Taxonomy], list[str]]:
    """Every readable version, and one line per file that is not."""
    found: dict[int, Taxonomy] = {}
    problems: list[str] = []
    files = sorted(layout.taxonomy.glob("*.yaml")) if layout.taxonomy.is_dir() else []
    for path in files:
        match = _FILE.fullmatch(path.name)  # a sync conflict copy does not match
        if match is None:
            continue
        try:
            if path.stat().st_size > yamlfile.MAX_BYTES:
                raise ValueError("larger than 1 MiB")
            taxonomy = Taxonomy.model_validate(yamlfile.load(path.read_text(encoding="utf-8-sig")))
            if taxonomy.version != int(match.group(1)):
                raise ValueError("the version does not match the file name")
        except (OSError, ValueError, ValidationError, yaml.YAMLError) as exc:
            problems.append(f"{path.name}: {str(exc).splitlines()[0]}")
            continue
        found[taxonomy.version] = taxonomy
    return found, problems


def get(layout: Layout, version: int) -> Taxonomy:
    versions, problems = load_all(layout)
    if version not in versions:
        raise TctError(
            ErrorCode.invalid_argument,
            f"there is no readable taxonomy version {version}",
            "kb_read with the view taxonomy (`tct taxonomy show`) gives the versions.",
            {"reason": "unknown_version", "problems": problems},
        )
    return versions[version]


def target(layout: Layout) -> Taxonomy | None:
    """The version the tree is meant to follow: the highest validated or applied one. A version
    validated after an applied one wins: the user validated it to file by it (gate G4)."""
    versions, _ = load_all(layout)
    kept = [v for v, t in versions.items() if t.status != "draft"]
    return versions[max(kept)] if kept else None


def _text(taxonomy: Taxonomy) -> bytes:
    data = taxonomy.model_dump(mode="json", by_alias=True, exclude_none=True)
    return yamlfile.dump(data).encode("utf-8")


def write(layout: Layout, taxonomy: Taxonomy) -> str:
    """Rewrite the file of an existing version. Returns its base-relative path."""
    path = _path(layout, taxonomy.version)
    write_atomic(path, _text(taxonomy))
    return f"{TCT_DIR}/taxonomy/{path.name}"


def create(layout: Layout, taxonomy: Taxonomy) -> Taxonomy:
    """Write a new version file, never over another one (a colleague may have taken the number)."""
    layout.taxonomy.mkdir(parents=True, exist_ok=True)
    staging = layout.tct / "tmp"
    staging.mkdir(parents=True, exist_ok=True)
    while True:
        staged = staging / f"taxonomy-v{taxonomy.version}-{taxonomy.updated_at[-9:-1]}.tmp"
        staged = staged.with_name(staged.name.replace(":", ""))
        write_atomic(staged, _text(taxonomy))
        try:
            move_no_clobber(staged, _path(layout, taxonomy.version))
            return taxonomy
        except FileExistsError:
            taxonomy = taxonomy.model_copy(update={"version": taxonomy.version + 1})


def mark_applied(layout: Layout, version: int, plan_id: str, at: str) -> bool:
    """A plan of ``version`` was applied: a validated version becomes ``applied``."""
    versions, _ = load_all(layout)
    taxonomy = versions.get(version)
    if taxonomy is None or taxonomy.status == "draft" or plan_id in taxonomy.applied_by:
        return False
    write(
        layout,
        taxonomy.model_copy(
            update={
                "status": "applied",
                "applied_by": [*taxonomy.applied_by, plan_id],
                "updated_at": at,
            }
        ),
    )
    return True
