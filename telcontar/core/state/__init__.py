"""Local operational state of a base: ``state.db`` (SQLite), its schema and its derived views.

The scanner itself (``telcontar.core.state.scan``) and the pre-qualification sweep that plugs into
it (``telcontar.core.state.prequal``) are not imported here: they need the repository layer, which
imports this package.
"""

from telcontar.core.state.classify import Change, Observed, Tracked, classify
from telcontar.core.state.cloud import (
    CloudPolicy,
    NullCloudPolicy,
    WindowsCloudPolicy,
    default_cloud_policy,
)
from telcontar.core.state.db import CatchUpReport, StateDB
from telcontar.core.state.jobstore import RoutingJobStore, SqliteJobStore
from telcontar.core.state.migrations import SCHEMA_VERSION
from telcontar.core.state.status import (
    FILE_STATES,
    PREQUAL_PRODUCER,
    FileState,
    Level,
    file_state,
    level,
)

__all__ = [
    "FILE_STATES",
    "PREQUAL_PRODUCER",
    "SCHEMA_VERSION",
    "CatchUpReport",
    "Change",
    "CloudPolicy",
    "FileState",
    "Level",
    "NullCloudPolicy",
    "Observed",
    "RoutingJobStore",
    "SqliteJobStore",
    "StateDB",
    "Tracked",
    "WindowsCloudPolicy",
    "classify",
    "default_cloud_policy",
    "file_state",
    "level",
]
