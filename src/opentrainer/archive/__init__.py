"""Archive v2 runtime.

The archive is the durable source of truth for external payloads.  Projection
tables are deliberately treated as rebuildable views of captured blobs and
immutable local events.
"""

from opentrainer.archive.reindex import (
    ArchiveReindexBlocked,
    ReindexItem,
    ReindexReport,
    reindex_raw_files,
)
from opentrainer.archive.replay import (
    AggregateComparison,
    ProjectionRegistry,
    ReplayBlocked,
    ReplayReport,
    TableComparison,
    capture_legacy_db_seed,
    default_projection_registry,
    replay_archive,
)
from opentrainer.archive.repository import (
    ArchiveCapture,
    ArchiveRepository,
    ProjectionOutcome,
)
from opentrainer.archive.verify import (
    ArchiveVerification,
    VerificationIssue,
    verify_archive,
)

__all__ = [
    "ArchiveCapture",
    "ArchiveReindexBlocked",
    "ArchiveRepository",
    "ArchiveVerification",
    "AggregateComparison",
    "ProjectionRegistry",
    "ProjectionOutcome",
    "ReindexItem",
    "ReindexReport",
    "ReplayBlocked",
    "ReplayReport",
    "TableComparison",
    "VerificationIssue",
    "capture_legacy_db_seed",
    "default_projection_registry",
    "reindex_raw_files",
    "replay_archive",
    "verify_archive",
]
