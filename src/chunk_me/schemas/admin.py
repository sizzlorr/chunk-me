"""Pydantic schemas for admin usage and operational telemetry endpoints."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AdminBudgetSummary(BaseModel):
    """Snapshot of the daily global AI USD budget counter."""

    model_config = ConfigDict(extra="forbid")

    allowed: bool
    spent_usd: float
    cap_usd: float
    remaining_usd: float
    date_utc: str


class AdminUsageResponse(BaseModel):
    """System-wide spend and active session upload summary for admin sessions."""

    model_config = ConfigDict(extra="forbid")

    budget: AdminBudgetSummary
    active_session_documents: int
    active_sessions: int
    demo_documents: int
    total_arena_runs: int
    generated_at: datetime
