from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal


@dataclass(frozen=True)
class Failure:
    kind: Literal["login", "rate_limited", "unavailable"]
    reason: str
    retry_after_seconds: int | None = None


@dataclass(frozen=True)
class Limit:
    window_minutes: int
    percent: float
    resets_at: datetime | None


@dataclass(frozen=True)
class Amount:
    value: Decimal
    unit: str


@dataclass(frozen=True)
class Credits:
    spent: Amount | None = None
    cap: Amount | None = None
    left: Amount | None = None
    total: Amount | None = None
    unlimited: bool = False
    failure: Failure | None = None


@dataclass(frozen=True)
class Reading:
    provider: Literal["claude", "codex"]
    read_at: datetime
    limits: tuple[Limit, ...] = ()
    credits: Credits | None = None
    failure: Failure | None = None
    plan: str | None = None
