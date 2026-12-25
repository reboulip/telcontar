"""``tct setup``: the setup wizard's steps (AL5a, INT-06).

Each step first lists what it would change on this machine (config files, the OS keyring, AI
runtime files, downloads, a base folder), then does it only when asked. The same answers twice
give an empty plan the second time and leave the install manifest's bytes as they were. Every
change is recorded under ``manifest.json["setup"]``, which ``tct uninstall setup`` reads. The
wizard prints the deny rules of a runtime; it never writes them into the runtime's settings.
"""

from __future__ import annotations

import json
import platform
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from telcontar.core import budget, machinepolicy
from telcontar.core.analysis.worklist import EXCERPT_TOKENS
from telcontar.core.client import KbClient
from telcontar.core.discovery import round_size
from telcontar.core.errors import ErrorCode, TctError
from telcontar.core.home import TctHome, legacy_1x_config_dir, user_home
from telcontar.core.inference import hardware, store
from telcontar.core.inference.manifest import load_manifest
from telcontar.core.repository.kbtoml import DEFAULT_PROFILE, KbSettings
from telcontar.core.repository.layout import LEGACY_DIR
from telcontar.core.tomlfile import read_toml
from telcontar.core.userconfig import Language, ProviderApi, load_user_config, update_user_config
from telcontar.agent.legacy_1x import provider_id, read_1x_settings
from telcontar.install import explorer
from telcontar.install.manage import install, installed, manifest_path, read_manifest, write_atomic
from telcontar.install.runtimes import RUNTIMES, InstallEnv

EXPLORER = r"HKCU\Software\Classes\Directory"
RECORD = ("config", "keyring", "models", "bases")
DISCOVERY_ROUNDS = 3
"""A discovery stops after at least two rounds that change nothing: three is the usual case."""


class ProviderAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = "default"
    base_url: str
    model: str
    api: ProviderApi = "chat_completions"
    api_version: str | None = None
    price_input_per_m: float | None = Field(default=None, ge=0)
    price_output_per_m: float | None = Field(default=None, ge=0)
    key_env: str | None = None
    """The environment variable that holds the key: an answer file never holds a key."""


class Answers(BaseModel):
    """What the wizard asks; an answer file gives the same fields (``tct setup --answers``)."""

    model_config = ConfigDict(extra="forbid")

    language: Language | None = None
    runtimes: list[str] = Field(default_factory=list)
    explorer: bool = False
    """Add the right-click menu of Windows Explorer."""
    provider: ProviderAnswer | None = None
    models: list[str] = Field(default_factory=list)
    base: str | None = None
    profile: str | None = None
    check: bool = True

    @model_validator(mode="before")
    @classmethod
    def _no_key(cls, data: Any) -> Any:
        provider = data.get("provider") if isinstance(data, dict) else None
        if isinstance(provider, dict) and "key" in provider:
            raise ValueError("an answer file never holds a key: name its variable in key_env")
        return data


def read_answers(path: Path) -> Answers:
    try:
        return Answers.model_validate(read_toml(path, error_code=ErrorCode.invalid_argument))
    except ValidationError as exc:
        problem = exc.errors()[0]
        where = ".".join(str(p) for p in problem["loc"]) or "the file"
        raise TctError(
            ErrorCode.invalid_argument,
            f"{path}: {where}: {problem['msg']}",
            "Fix the answer file; `tct setup --help` lists its fields.",
        ) from None


def provider_1x(home: TctHome) -> ProviderAnswer | None:
    """The model of telcontar 1.x, to start from: only while 2.x uses none, and only if 2.x may use it."""
    from telcontar.agent import providers

    found = read_1x_settings(legacy_1x_config_dir())
    url, model = found.get("LLM_BASE_URL"), found.get("LLM_MODEL")
    if (
        not url
        or not model
        or providers.url_problem(url)
        or load_user_config(home).runtime.provider
    ):
        return None
    try:
        machinepolicy.check_provider(url, model)
    except TctError:
        return None
    version = found.get("LLM_API_VERSION") or None
    return ProviderAnswer(id=provider_id(url), base_url=url, model=model, api_version=version)


@dataclass
class Step:
    name: str
    changes: list[str] = field(default_factory=list)
    """What it changes on this machine (or would change, in a plan)."""
    notes: list[str] = field(default_factory=list)
    """Facts to show; nothing changed."""


@dataclass
class Setup:
    answers: Answers
    home: TctHome
    env: InstallEnv
    command: str = "tct"
    key: str | None = None
    """The provider's key, from ``key_env`` or asked at a terminal. Never shown, never recorded."""
    record: dict[str, set[str]] = field(default_factory=lambda: {k: set() for k in RECORD})
    kb_id: str | None = None
    """The base of the answers, once it is open."""


def _language(s: Setup, apply: bool) -> Step:
    step, want = Step("language"), s.answers.language
    if want and load_user_config(s.home).language != want:
        step.changes.append(f"set language = {want} in {s.home.config_file}")
        if apply:
            update_user_config(s.home, {"language": want})
            s.record["config"].add("language")
    return step


def _runtimes(s: Setup, apply: bool) -> Step:
    step = Step("runtimes")
    done = installed(s.home)
    found = [r.label for rid, r in RUNTIMES.items() if r.detected(s.env) and rid not in done]
    if found and not s.answers.runtimes:
        step.notes.append(f"found, not connected: {', '.join(found)}")
    for rid in s.answers.runtimes:
        if rid not in RUNTIMES:
            raise TctError(
                ErrorCode.invalid_argument,
                f"unknown runtime {rid!r}",
                f"Choose from: {', '.join(RUNTIMES)}.",
            )
        runtime = RUNTIMES[rid]
        result = install(rid, s.home, s.env, command=s.command, dry_run=not apply)
        step.changes += [f"{runtime.label}: {c}" for c in result.changes]
        step.notes += [f"{runtime.label}: {n}" for n in result.notes]
        if result.snippet:
            step.notes.append(result.snippet)
        if result.deny:
            step.notes.append(
                f"{runtime.label}: telcontar never deletes, but a shell can. To block it, add "
                f"deny rules ({runtime.deny_where}): {', '.join(result.deny)}"
            )
    return step


def _explorer(s: Setup, apply: bool) -> Step:
    """The right-click menu. ``explorer.install`` records it: ``tct uninstall explorer`` removes it."""
    step = Step("explorer")
    if not s.answers.explorer:
        return step
    done = explorer.install(
        s.home, command=s.command, language=s.answers.language, dry_run=not apply
    )
    if done.changes:  # one menu, not one line for each registry key
        step.changes.append(f"add the Telcontar menu to the right-click of folders ({EXPLORER})")
    step.notes += done.notes
    return step


def _provider(s: Setup, apply: bool) -> Step:
    from telcontar.agent import providers  # no Pydantic AI: keyring and config only

    step, p = Step("provider"), s.answers.provider
    if p is None:
        return step
    keys = providers.make_keystore()  # the keyring goes through the runtime's own seam
    providers.check_id(p.id)
    if problem := providers.url_problem(p.base_url):
        raise TctError(ErrorCode.invalid_argument, f"provider {p.id}: {problem}")
    machinepolicy.check_provider(p.base_url, p.model)
    entry = p.model_dump(exclude={"id", "key_env"})
    config = load_user_config(s.home)
    now = config.providers.get(p.id)
    entry_new = now is None or {k: getattr(now, k) for k in entry} != entry
    if entry_new:
        step.changes.append(f"write [providers.{p.id}] in {s.home.config_file}")
    use_new = config.runtime.provider != p.id
    if use_new:
        step.changes.append(f"use provider {p.id} for the embedded runtime")
    key = s.key
    if key is not None and keys.get(p.id) != key:
        step.changes.append(f"store the key of provider {p.id} in the OS keyring")
    elif key is None and (key := _key_1x(keys, p)):
        step.changes.append(f"copy the telcontar 1.x key to provider {p.id} in the OS keyring")
    elif key is None:
        step.notes.append(f"no key given for {p.id}: a key stored before stays in use")
    if apply and step.changes:
        update_user_config(
            s.home, {"providers": {p.id: entry}, "runtime": {"provider": p.id}}
        )  # an unset field is removed, as runtime.provider_set does
        if now is None:  # only what this run made: uninstall must not remove the user's own
            s.record["config"].add(f"providers.{p.id}")
        if use_new:
            s.record["config"].add("runtime.provider")
        stored = keys.get(p.id)
        if key is not None and stored != key:
            keys.set(p.id, key)
            if stored is None:
                s.record["keyring"].add(p.id)
    return step


def _key_1x(keys: Any, provider: ProviderAnswer) -> str | None:
    """The key of 1.x, for the endpoint 1.x used it with and no other, when 2.x has none."""
    if read_1x_settings(legacy_1x_config_dir()).get("LLM_BASE_URL") != provider.base_url:
        return None
    try:
        found = None if keys.has(provider.id) else keys.read_legacy_1x()
    except TctError:  # no keyring: the check at the end says so
        return None
    return str(found) if found else None


def model_facts(home: TctHome) -> tuple[list[str], dict[str, bool]]:
    """What the user reads before any download, and which models this machine runs well."""
    facts, arch = hardware.detect(home.models_dir), platform.machine() or "unknown"
    avx2 = {True: "yes", False: "no", None: "unknown"}[facts.avx2]
    ram = f"{facts.ram_mb} MB RAM" if facts.ram_mb is not None else "RAM unknown"
    lines = [f"this machine: {arch}, {ram}, AVX2 {avx2}, {facts.disk_free_mb} MB free"]
    fits: dict[str, bool] = {}
    for key, e in load_manifest().items():
        origin = f"{e.publisher} (base {e.base_model}, {e.base_publisher})"
        if e.chinese_origin:
            origin += ", Chinese origin"
        speed = "pages/s" if "ocr" in e.tasks else "documents/s at 1,000 tokens"
        lines.append(
            f"{key}: {', '.join(e.tasks)}; {e.size_mb} MB; {e.docs_per_s} {speed} "
            f"on a 2 vCPU host; quality: {e.quality or 'not measured'}; licence "
            f"{e.licence}; {origin}"
        )
        fits[key] = (
            facts.ram_mb is None or facts.ram_mb >= 2 * e.ram_mb
        ) and facts.avx2 is not False
        if not fits[key]:
            lines.append(f"{key}: this machine is short for it (needs {2 * e.ram_mb} MB RAM, AVX2)")
    return lines, fits


def _models(s: Setup, apply: bool) -> Step:
    step = Step("models")
    if not s.answers.models:
        return step
    machinepolicy.check_local_inference()  # in the plan already, not at the first download
    manifest = load_manifest()
    unknown = [k for k in s.answers.models if k not in manifest]
    if unknown:
        raise TctError(
            ErrorCode.invalid_argument,
            f"unknown model: {', '.join(unknown)}",
            f"The models of this version are: {', '.join(manifest)}.",
        )
    step.notes += model_facts(s.home)[0]
    if missing := store.extras_missing():
        step.notes.append(
            f"the local extra is not installed (missing: {', '.join(missing)}): reinstall with "
            "`uv tool install 'telcontar[local]'`"
        )
    mirror = load_user_config(s.home).models.mirror
    for key in s.answers.models:
        entry = manifest[key]
        names = set(store.missing_files(s.home, entry))
        if not names:
            continue
        size = round(sum(f.size for f in entry.files if f.path in names) / 1e6, 1)
        step.changes.append(
            f"download {size} MB of {key} from {mirror or store.DEFAULT_SOURCE} "
            f"to {store.model_dir(s.home, entry)}"
        )
        if apply:
            store.pull(s.home, entry, mirror)
            s.record["models"].add(key)
    return step


def discovery_estimate(documents: int, price: budget.Price | None) -> str:
    """What a first discovery costs with the embedded runtime: a few rounds of excerpts.

    shortcut: three rounds of whole excerpts, the default sample settings; count the rounds of
    past discoveries if the figure drifts."""
    ratio, cap = KbSettings.discovery_ratio, KbSettings.discovery_cap  # a new base's defaults
    per_round = round_size(documents, ratio, cap, documents)
    read = min(documents, DISCOVERY_ROUNDS * per_round)
    estimate = budget.estimate([EXCERPT_TOKENS] * read, read)
    tokens = budget.runtime_tokens(estimate, "L2")
    line = (
        f"a first discovery reads about {read} of its {documents} documents: about {tokens} tokens"
    )
    if price is not None:
        out = estimate.output_tokens
        line += f", about {round(budget.cost(price, tokens - out, out), 2)} USD at your price"
    return line


async def _base(s: Setup, apply: bool, client: KbClient | None) -> Step:
    step, folder = Step("base"), s.answers.base
    if folder is None:
        return step
    parts = Path(folder).parts
    if parts[:1] != ("~",) and not Path(folder).is_absolute():
        # the daemon's working folder is the TCT home: a relative folder would land there
        raise TctError(
            ErrorCode.invalid_argument, f"{folder} is not a full path", "Give the full path."
        )
    root = (user_home().joinpath(*parts[1:]) if parts[:1] == ("~",) else Path(folder)).resolve()
    if not root.is_dir():
        raise TctError(ErrorCode.invalid_argument, f"{root} is not a folder", "Create it first.")
    fresh = not (root / ".tct").is_dir()
    from_1x = fresh and (root / LEGACY_DIR).is_dir()
    if from_1x:
        step.changes.append(f"migrate the telcontar 1.x base in {root} to version 2, scan it")
    elif fresh:
        machinepolicy.check_profile(s.answers.profile or DEFAULT_PROFILE)  # in the plan already
        step.changes.append(f"create a base in {root} (its state goes in {root / '.tct'}), scan it")
    if not apply or client is None:
        return step
    if from_1x:  # its profile is the one that fits what 1.x knew
        await client.call("kb.migrate", {"path": str(root)})
        s.record["bases"].add(str(root))
    elif fresh:
        params: dict[str, Any] = {"path": str(root)}
        if s.answers.profile:
            params["profile"] = s.answers.profile
        await client.call("kb.init", params)
        s.record["bases"].add(str(root))
    s.kb_id = kb_id = (await client.open_kb(str(root)))["kb_id"]
    if fresh:
        started = await client.call("kb.scan", {"kb": kb_id})
        await client.job_wait(started["job_id"])
    status = await client.call("kb.status", {"kb": kb_id})
    p = s.answers.provider
    price = None
    if p and p.price_input_per_m is not None and p.price_output_per_m is not None:
        price = budget.Price(input_per_m=p.price_input_per_m, output_per_m=p.price_output_per_m)
    step.notes.append(discovery_estimate(int(status["documents"]["tracked"]), price))
    return step


async def _check(s: Setup) -> Step:
    """Each connected runtime has its entry, the local models are intact, the model answers."""
    step = Step("check")
    for rid in installed(s.home):
        step.notes.append(f"{RUNTIMES[rid].label}: the telcontar entry is in place")
    manifest = load_manifest()
    for key in sorted(k for k in s.answers.models if k in manifest):
        problems = store.verify(s.home, manifest[key])
        step.notes.append(f"{key}: {'intact' if not problems else 'PROBLEM ' + str(problems[0])}")
    config = load_user_config(s.home)
    step.notes.append(f"egress mode: {config.egress.mode}")
    if config.runtime.provider and s.answers.check:
        from telcontar.agent import model, providers

        try:
            provider = providers.resolve(config)
            built = model.build_model(
                provider, providers.api_key(provider.id), config.runtime.reasoning_effort
            )
            await model.check(built, provider.id)
            step.notes.append(f"provider {provider.id}: {provider.model} answers")
        except TctError as exc:
            reason = (exc.data or {}).get("reason", str(exc.code))
            step.notes.append(
                f"provider {config.runtime.provider}: PROBLEM {reason}: {exc.message}"
            )
    return step


STEPS = ("language", "runtimes", "explorer", "provider", "models", "base", "check")


async def run(
    s: Setup,
    *,
    apply: bool,
    client: KbClient | None = None,
    at: Callable[[int], None] = lambda _: None,
) -> list[Step]:
    """The steps in order: a plan when ``apply`` is false, else the changes made and the check.
    ``at`` hears the index in ``STEPS`` of each step that starts."""
    steps: list[Step] = []
    try:  # a step that fails partway still leaves what the earlier steps changed on record
        for index, step in enumerate((_language, _runtimes, _explorer, _provider, _models)):
            at(index)
            steps.append(step(s, apply))
        at(STEPS.index("base"))
        steps.append(await _base(s, apply, client))
        if apply:
            at(STEPS.index("check"))
            steps.append(await _check(s))
    finally:
        if apply:
            _save_record(s)
    return steps


def _save_record(s: Setup) -> None:
    """Add what this run changed to ``manifest["setup"]``; the file is left alone otherwise."""
    manifest = read_manifest(s.home)
    found = manifest.get("setup")
    old: dict[str, Any] = found if isinstance(found, dict) else {}
    new = {k: sorted(set(old.get(k, [])) | s.record[k]) for k in RECORD}
    if new != {k: old.get(k, []) for k in RECORD}:
        manifest["setup"] = new
        write_atomic(manifest_path(s.home), json.dumps(manifest, indent=2).encode("utf-8"))
