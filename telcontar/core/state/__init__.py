"""Local operational state of a base: ``state.db`` (SQLite), its schema and its derived views.

The scanner itself (``telcontar.core.state.scan``) is not imported here: it needs the repository
layer, which imports this package.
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
from telcontar.core.state.status import FILE_STATES, FileState, file_state

__all__ = [
    "FILE_STATES",
    "SCHEMA_VERSION",
    "CatchUpReport",
    "Change",
    "CloudPolicy",
    "FileState",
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
]
