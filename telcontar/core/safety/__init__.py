"""Safety primitives: path confinement, no-overwrite, injection delimiter.

The keystore is deliberately **not** re-exported here: ``from telcontar.core.safety import
keystore`` is an explicit import, so the core and the MCP facade never pull ``keyring`` in by
accident (DEP-05, and the startup budget of ``tct mcp``).
"""

from telcontar.core.safety.collisions import (
    CollisionPolicy,
    check_no_overwrite,
    collision_key,
    free_path,
    is_taken,
    resolve_collision,
)
from telcontar.core.safety.confinement import (
    BasePath,
    confine,
    is_reserved,
    relative_posix,
    windows_path_problem,
)
from telcontar.core.safety.delimiter import (
    DELIMITER_NOTICE,
    UNTRUSTED_BEGIN,
    UNTRUSTED_END,
    neutralise_markers,
    one_line,
    wrap_untrusted,
)

__all__ = [
    "DELIMITER_NOTICE",
    "UNTRUSTED_BEGIN",
    "UNTRUSTED_END",
    "BasePath",
    "CollisionPolicy",
    "check_no_overwrite",
    "collision_key",
    "confine",
    "free_path",
    "is_reserved",
    "is_taken",
    "neutralise_markers",
    "one_line",
    "relative_posix",
    "resolve_collision",
    "windows_path_problem",
    "wrap_untrusted",
]
