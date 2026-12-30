"""In-process typed event bus and core domain events."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from threading import Lock
from typing import Any, Callable, TypeVar

from .models import SalePayment, utc_now_iso

T = TypeVar("T")
EventHandler = Callable[[Any], Any]


@dataclass(frozen=True)
class SaleCompleted:
    """Published after a sale and its payment lines are persisted."""

    sale_id: int
    subtotal_crc: int
    total_crc: int
    customer_id: int | None
    status: str
    payments: tuple[SalePayment, ...]
    created_at: str
    occurred_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class CreditLimitExceeded:
    """Published when a credit charge would exceed a customer's credit limit."""

    customer_id: int
    balance_crc: int
    credit_limit_crc: int
    charge_crc: int
    exceeded_by_crc: int
    sale_id: int | None = None
    confirmed: bool = False
    occurred_at: str = field(default_factory=utc_now_iso)


class EventBus:
    """Minimal synchronous pub/sub bus keyed by event class."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._subscribers: dict[type[Any], list[EventHandler]] = defaultdict(list)

    def subscribe(self, event_type: type[T], handler: Callable[[T], Any]) -> None:
        with self._lock:
            handlers = self._subscribers[event_type]
            if handler not in handlers:
                handlers.append(handler)

    def unsubscribe(self, event_type: type[T], handler: Callable[[T], Any]) -> None:
        with self._lock:
            handlers = self._subscribers.get(event_type)
            if handlers and handler in handlers:
                handlers.remove(handler)

    def publish(self, event: Any) -> list[Any]:
        with self._lock:
            handlers = list(self._subscribers.get(type(event), ()))
        return [handler(event) for handler in handlers]

    def clear(self) -> None:
        with self._lock:
            self._subscribers.clear()
