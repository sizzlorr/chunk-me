"""Redis daily global AI spend circuit-breaker."""

import inspect
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from redis.asyncio import Redis

from chunk_me.core.config import Settings
from chunk_me.core.logging import get_logger
from chunk_me.core.redis import get_redis
from chunk_me.core.security import get_app_settings

_BUDGET_KEY_PREFIX = "budget:daily"
_BUDGET_KEY_TTL_SECONDS = 60 * 60 * 48
EMBEDDING_COST_PER_1M_TOKENS_USD = 0.15
OPENROUTER_EMBEDDING_COST_PER_1M_TOKENS_USD = 0.02

# Atomic check-and-hold: rejects if current spend already meets or exceeds cap,
# otherwise increments by the conservative estimate and refreshes TTL.
_RESERVE_BUDGET_LUA = """
local key = KEYS[1]
local estimate = tonumber(ARGV[1])
local cap = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])

local current = tonumber(redis.call('GET', key) or '0')
if current >= cap then
    return {0, tostring(current)}
end
local updated = tonumber(redis.call('INCRBYFLOAT', key, estimate))
redis.call('EXPIRE', key, ttl)
return {1, tostring(updated)}
"""

# Atomic delta settlement: applies (actual - reserved) and clamps at >= 0.0.
_RECONCILE_BUDGET_LUA = """
local key = KEYS[1]
local delta = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])

local current = tonumber(redis.call('GET', key) or '0')
local updated = current + delta
if updated < 0 then
    updated = 0
end
redis.call('SET', key, string.format('%.8f', updated), 'EX', ttl)
return tostring(updated)
"""


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    """Snapshot of the daily global AI budget counter."""

    allowed: bool
    spent_usd: float
    cap_usd: float
    remaining_usd: float
    date_utc: str
    unavailable: bool = False


@dataclass(frozen=True, slots=True)
class BudgetReservation:
    """Pre-hold lease returned by ``DailyBudgetTracker.reserve``."""

    allowed: bool
    key: str
    reserved_usd: float
    spent_usd: float
    cap_usd: float
    date_utc: str
    unavailable: bool = False


def _seconds_until_utc_midnight(now: datetime | None = None) -> int:
    """Compute seconds remaining until 00:00:00 UTC of the next day."""
    current = (now or datetime.now(tz=UTC)).astimezone(UTC)
    next_midnight = (current + timedelta(days=1)).replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    return max(1, int((next_midnight - current).total_seconds()))


class DailyBudgetTracker:
    """Tracks and enforces a daily global USD spend ceiling in Redis."""

    def __init__(
        self,
        redis_client: Redis | None,
        *,
        daily_cap_usd: float,
        fail_closed: bool = False,
    ) -> None:
        self._redis = redis_client
        self._daily_cap_usd = daily_cap_usd
        self._fail_closed = fail_closed
        self._logger = get_logger(__name__)

    def key_for_date(self, date_utc: str | None = None) -> str:
        """Return the canonical Redis key for ``date_utc`` (defaults to today UTC)."""
        resolved_date = date_utc or datetime.now(tz=UTC).strftime("%Y-%m-%d")
        return f"{_BUDGET_KEY_PREFIX}:{resolved_date}"

    async def get_status(self, *, now: datetime | None = None) -> BudgetStatus:
        """Inspect current UTC daily spend and whether new AI calls are allowed."""
        current = (now or datetime.now(tz=UTC)).astimezone(UTC)
        date_utc = current.strftime("%Y-%m-%d")
        if self._daily_cap_usd <= 0.0 or self._redis is None:
            cap = max(0.0, self._daily_cap_usd)
            return BudgetStatus(
                allowed=True,
                spent_usd=0.0,
                cap_usd=cap,
                remaining_usd=cap,
                date_utc=date_utc,
            )

        key = self.key_for_date(date_utc)
        try:
            raw_call: Any = self._redis.get(key)
            raw = await raw_call if inspect.isawaitable(raw_call) else raw_call
        except Exception as exc:
            self._logger.warning("budget_check_redis_failed", error=str(exc))
            if self._fail_closed:
                return BudgetStatus(
                    allowed=False,
                    spent_usd=0.0,
                    cap_usd=self._daily_cap_usd,
                    remaining_usd=0.0,
                    date_utc=date_utc,
                    unavailable=True,
                )
            return BudgetStatus(
                allowed=True,
                spent_usd=0.0,
                cap_usd=self._daily_cap_usd,
                remaining_usd=self._daily_cap_usd,
                date_utc=date_utc,
            )

        spent_usd = 0.0
        if raw is not None:
            decoded = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
            try:
                spent_usd = max(0.0, float(decoded))
            except ValueError:
                spent_usd = 0.0

        allowed = spent_usd < self._daily_cap_usd
        remaining_usd = max(0.0, round(self._daily_cap_usd - spent_usd, 6))
        return BudgetStatus(
            allowed=allowed,
            spent_usd=spent_usd,
            cap_usd=self._daily_cap_usd,
            remaining_usd=remaining_usd,
            date_utc=date_utc,
        )

    async def record_spend(self, amount_usd: float, *, now: datetime | None = None) -> float:
        """Atomically add ``amount_usd`` to today's UTC counter and refresh its 48h TTL."""
        if amount_usd <= 0.0 or self._redis is None:
            return 0.0

        current = (now or datetime.now(tz=UTC)).astimezone(UTC)
        key = self.key_for_date(current.strftime("%Y-%m-%d"))
        try:
            incr_call: Any = self._redis.incrbyfloat(key, round(amount_usd, 8))
            updated = float(await incr_call if inspect.isawaitable(incr_call) else incr_call)
            expire_call: Any = self._redis.expire(key, _BUDGET_KEY_TTL_SECONDS)
            if inspect.isawaitable(expire_call):
                await expire_call
            return updated
        except Exception as exc:
            self._logger.warning("budget_record_redis_failed", error=str(exc))
            return 0.0

    async def reserve(
        self,
        estimate_usd: float,
        *,
        now: datetime | None = None,
    ) -> BudgetReservation:
        """Atomically pre-hold ``estimate_usd`` against today's cap unless already exhausted."""
        current = (now or datetime.now(tz=UTC)).astimezone(UTC)
        date_utc = current.strftime("%Y-%m-%d")
        key = self.key_for_date(date_utc)
        if self._daily_cap_usd <= 0.0 or self._redis is None:
            cap = max(0.0, self._daily_cap_usd)
            return BudgetReservation(
                allowed=True,
                key=key,
                reserved_usd=0.0,
                spent_usd=0.0,
                cap_usd=cap,
                date_utc=date_utc,
            )

        hold = round(max(0.0, float(estimate_usd)), 8)
        try:
            raw_call: Any = self._redis.eval(
                _RESERVE_BUDGET_LUA,
                1,
                key,
                f"{hold:.8f}",
                f"{self._daily_cap_usd:.8f}",
                str(_BUDGET_KEY_TTL_SECONDS),
            )
            raw: Any = await raw_call if inspect.isawaitable(raw_call) else raw_call
            if not isinstance(raw, list | tuple) or len(raw) < 2:
                raise RuntimeError("Unexpected Redis budget reserve Lua return value")
            allowed = int(raw[0]) == 1
            raw_spent = raw[1].decode("utf-8") if isinstance(raw[1], bytes) else str(raw[1])
            spent_usd = max(0.0, float(raw_spent))
            return BudgetReservation(
                allowed=allowed,
                key=key,
                reserved_usd=hold if allowed else 0.0,
                spent_usd=spent_usd,
                cap_usd=self._daily_cap_usd,
                date_utc=date_utc,
            )
        except Exception as exc:
            self._logger.warning("budget_reserve_redis_failed", error=str(exc))
            if self._fail_closed:
                return BudgetReservation(
                    allowed=False,
                    key=key,
                    reserved_usd=0.0,
                    spent_usd=0.0,
                    cap_usd=self._daily_cap_usd,
                    date_utc=date_utc,
                    unavailable=True,
                )
            return BudgetReservation(
                allowed=True,
                key=key,
                reserved_usd=0.0,
                spent_usd=0.0,
                cap_usd=self._daily_cap_usd,
                date_utc=date_utc,
            )

    async def reconcile(
        self,
        reservation: BudgetReservation,
        *,
        actual_usd: float,
    ) -> float:
        """Settle ``actual_usd - reservation.reserved_usd`` on the reserved UTC date key."""
        if self._redis is None or not reservation.allowed:
            return 0.0

        clamped_actual = round(max(0.0, float(actual_usd)), 8)
        if reservation.reserved_usd == 0.0 and clamped_actual == 0.0:
            return 0.0

        delta = round(clamped_actual - reservation.reserved_usd, 8)
        try:
            raw_call: Any = self._redis.eval(
                _RECONCILE_BUDGET_LUA,
                1,
                reservation.key,
                f"{delta:.8f}",
                str(_BUDGET_KEY_TTL_SECONDS),
            )
            raw: Any = await raw_call if inspect.isawaitable(raw_call) else raw_call
            decoded = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
            return max(0.0, float(decoded))
        except Exception as exc:
            self._logger.warning("budget_reconcile_redis_failed", error=str(exc))
            return 0.0


async def require_daily_budget(
    request: Request,
    redis_client: Redis = Depends(get_redis),
    settings: Settings = Depends(get_app_settings),
) -> None:
    """FastAPI dependency rejecting new LLM/embedding operations once daily USD cap hits."""
    tracker = getattr(request.app.state, "budget_tracker", None)
    if not isinstance(tracker, DailyBudgetTracker):
        tracker = DailyBudgetTracker(
            redis_client,
            daily_cap_usd=settings.daily_budget_usd_cap,
            fail_closed=settings.app_env == "production",
        )

    status_result = await tracker.get_status()
    if not status_result.allowed:
        if status_result.unavailable:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Daily AI budget service temporarily unavailable. Please retry shortly.",
                headers={"Retry-After": "5"},
            )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"Daily global AI budget cap (${status_result.cap_usd:.2f}) has been reached. "
                "Budget resets at 00:00 UTC."
            ),
            headers={
                "Retry-After": str(_seconds_until_utc_midnight()),
                "X-Budget-Cap-USD": f"{status_result.cap_usd:.4f}",
                "X-Budget-Spent-USD": f"{status_result.spent_usd:.4f}",
            },
        )
