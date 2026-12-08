"""Tier-0 local inference (ADR-14): small ONNX models run on this machine.

Importing this package pulls in only the standard library and pydantic. The inference code
(``gliner``) imports ``onnxruntime``, ``numpy`` and ``tokenizers`` inside its factories, so the
daemon, the CLI and the MCP server start without them.
"""

from telcontar.core.inference.manifest import ModelEntry, ModelFile, load_manifest, model_for
from telcontar.core.inference.routing import Route, route

__all__ = ["ModelEntry", "ModelFile", "Route", "load_manifest", "model_for", "route"]
