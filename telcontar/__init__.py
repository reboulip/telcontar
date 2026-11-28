"""Telcontar 2.x: local knowledge-management engine (ADR-21)."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("telcontar")
except PackageNotFoundError:
    __version__ = "0.0.0+unknown"
