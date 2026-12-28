"""Business logic for persisted RAG benchmark reports, failure taxonomy, and visibility."""

from chunk_me.services.results.builder import (
    _enrich_experiment_meta,
    build_payload_from_arena_runs,
)
from chunk_me.services.results.errors import (
    ReportLimitExceededError,
    ReportNotFoundError,
    ReportPayloadTooLargeError,
    ReportPermissionError,
    ReportRunsNotFoundError,
    ReportSlugConflictError,
)
from chunk_me.services.results.prod_publish import (
    ProdPublishError,
    get_prod_publish_config,
    publish_report_to_prod,
)
from chunk_me.services.results.repository import (
    create_report,
    delete_report,
    get_report_for_session,
    list_reports,
    lookup_report,
    resolve_unique_slug,
    serialize_report_detail,
    serialize_report_summary,
    slugify_title,
    update_report,
)
from chunk_me.services.results.taxonomy import (
    classify_side_failure,
    compute_failure_taxonomy,
    compute_report_total_cost,
    is_abstention_entry,
)

__all__ = [
    "ProdPublishError",
    "ReportLimitExceededError",
    "ReportNotFoundError",
    "ReportPayloadTooLargeError",
    "ReportPermissionError",
    "ReportRunsNotFoundError",
    "ReportSlugConflictError",
    "_enrich_experiment_meta",
    "build_payload_from_arena_runs",
    "classify_side_failure",
    "compute_failure_taxonomy",
    "compute_report_total_cost",
    "create_report",
    "delete_report",
    "get_prod_publish_config",
    "get_report_for_session",
    "is_abstention_entry",
    "list_reports",
    "lookup_report",
    "publish_report_to_prod",
    "resolve_unique_slug",
    "serialize_report_detail",
    "serialize_report_summary",
    "slugify_title",
    "update_report",
]
