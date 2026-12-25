"""The packaged manifest of tier-0 models and the routing of tasks."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from telcontar.core.home import TctHome
from telcontar.core.inference import manifest, routing, store
from telcontar.core.inference.manifest import load_manifest, model_for, parse_manifest
from telcontar.core.userconfig import UserConfig
from tests.support.tier0 import install, tiny_entry


def test_the_manifest_pins_its_models_and_says_which_come_from_china() -> None:
    models = load_manifest()
    assert set(models) == {"gliner25-multi-int4", "gliner25-decide-q8", "ppocrv5-latin"}
    entities = models["gliner25-multi-int4"]
    assert entities.producer == "tct-tier0/gliner25-multi-int4@1"
    assert len(entities.revision) == 40 and all(len(f.sha256) == 64 for f in entities.files)
    assert entities.labels["email address"] == "email"
    assert entities.thresholds["organisation"] == 0.85
    assert models["gliner25-decide-q8"].arch == "gliner2-decide"
    assert [m.key for m in models.values() if m.chinese_origin] == ["ppocrv5-latin"]
    detector = models["ppocrv5-latin"].files[0]  # in another repository than the entry
    assert store.url_for(models["ppocrv5-latin"], detector, "https://mirror/") == (
        "https://mirror/PaddlePaddle/PP-OCRv5_mobile_det_onnx/resolve/"
        "e6f4fa85f00e168c862bc462aebca69eef9b3d3d/inference.onnx"
    )


def test_a_task_finds_its_model_and_some_tasks_have_none() -> None:
    assert model_for("pii") is not None and model_for("pii").key == "gliner25-multi-int4"
    assert model_for("classify").key == "gliner25-decide-q8"
    assert model_for("summarise") is None


def test_a_manifest_entry_must_have_a_sha256_and_a_unique_key() -> None:
    good = """[[model]]
key = "a"
version = 1
arch = "gliner2-decide"
tasks = ["classify"]
repo = "x/y"
revision = "%s"
licence = "mit"
publisher = "p"
base_model = "b"
base_publisher = "p"
chinese_origin = false
quantisation = "q"
provenance = "t"
docs_per_s = 1.0
ram_mb = 1
files = [{ path = "f", size = 1, sha256 = "%s" }]
""" % ("a" * 40, "b" * 64)
    assert parse_manifest(good)["a"].files[0].path == "f"
    with pytest.raises(ValidationError):
        parse_manifest(good.replace("b" * 64, ""))
    with pytest.raises(ValueError, match="twice"):
        parse_manifest(good + "\n" + good)


def test_importing_the_inference_package_loads_no_heavy_library() -> None:
    import subprocess
    import sys

    code = (
        "import sys, telcontar.core.inference, telcontar.core.inference.gliner;"
        "print([m for m in ('onnxruntime','numpy','tokenizers') if m in sys.modules])"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


# -- routing ----------------------------------------------------------------------------------------


@pytest.fixture
def home(tmp_path: Path) -> TctHome:
    return TctHome(tmp_path / "home")


@pytest.fixture
def tiny(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        routing, "model_for", lambda task: tiny_entry() if task in ("pii",) else None
    )


def test_the_g0_defaults_route_entities_local_and_the_rest_to_the_runtime() -> None:
    config = UserConfig()
    assert [config.routing.entities, config.routing.pii, config.routing.pair_presort] == [
        "local"
    ] * 3
    assert [getattr(config.routing, t) for t in ("prequalify", "classify", "summarise")] == [
        "runtime"
    ] * 3


def test_a_runtime_task_needs_no_model_and_a_lexical_task_needs_no_weights(home: TctHome) -> None:
    assert routing.route("classify", UserConfig(), home).where == "runtime"
    assert routing.route("pair_presort", UserConfig(), home) == routing.Route(
        task="pair_presort", where="local"
    )


def test_local_without_the_weights_falls_back_to_the_runtime_with_a_warning(
    home: TctHome, tiny: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing.store, "extras_missing", list)
    result = routing.route("pii", UserConfig(), home)
    assert result.where == "runtime" and result.model is None
    assert result.warning and "tct models pull" in result.warning


def test_local_with_the_weights_runs_the_model(
    home: TctHome, tiny: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(home, tiny_entry())
    monkeypatch.setattr(routing.store, "extras_missing", list)
    result = routing.route("pii", UserConfig(), home)
    assert (result.where, result.model, result.warning) == ("local", "tiny", None)
    monkeypatch.setattr(routing.store, "extras_missing", lambda: ["onnxruntime"])
    fallback = routing.route("pii", UserConfig(), home)
    assert fallback.where == "runtime" and "onnxruntime" in (fallback.warning or "")


def test_a_task_routed_local_that_has_no_model_falls_back_with_a_warning(home: TctHome) -> None:
    config = UserConfig.model_validate({"routing": {"summarise": "local"}})
    result = routing.route("summarise", config, home)
    assert result.where == "runtime" and "no local model" in (result.warning or "")


def test_the_user_can_route_a_task_to_the_runtime(home: TctHome) -> None:
    config = UserConfig.model_validate({"routing": {"entities": "runtime"}})
    assert routing.route("entities", config, home).where == "runtime"
    assert manifest.load_manifest.cache_info().currsize >= 1
