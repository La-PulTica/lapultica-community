"""Domain models, validation helpers, and errors for La PulTica core."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

CREDIT_PAYMENT_METHODS: tuple[str, ...] = ("cash", "sinpe")
LEDGER_ENTRY_TYPES: tuple[str, ...] = ("charge", "payment")


class CoreError(Exception):
    """Base exception for core domain errors."""


class ValidationError(CoreError):
    """Raised when domain or CRC invariants are violated."""


class CustomerPhoneConflictError(CoreError):
    """Raised when another customer already uses the normalized phone number."""

    def __init__(self, *, customer_id: int, customer_name: str, phone: str) -> None:
        self.customer_id = customer_id
        self.customer_name = customer_name
        self.phone = phone
        super().__init__(
            f"El teléfono ya está registrado para el cliente '{customer_name}' "
            f"(#{customer_id})"
        )


class NotFoundError(CoreError):
    """Raised when a referenced entity does not exist."""


class CreditLimitError(CoreError):
    """Raised when a credit charge exceeds a customer's limit without confirmation."""

    def __init__(
        self,
        *,
        customer_id: int,
        balance_crc: int,
        credit_limit_crc: int,
        charge_crc: int,
        exceeded_by_crc: int,
    ) -> None:
        self.customer_id = customer_id
        self.balance_crc = balance_crc
        self.credit_limit_crc = credit_limit_crc
        self.charge_crc = charge_crc
        self.exceeded_by_crc = exceeded_by_crc
        super().__init__(
            f"El fiado excede el límite del cliente {customer_id} por {exceeded_by_crc} CRC"
        )


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def require_crc_int(
    value: Any,
    field_name: str,
    *,
    allow_zero: bool = False,
    allow_none: bool = False,
) -> int | None:
    """Validate that a CRC amount is a whole integer (never bool, float, or string)."""
    if value is None:
        if allow_none:
            return None
        raise ValidationError(f"{field_name} no puede ser nulo")
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(
            f"{field_name} debe ser un entero en colones (CRC), sin decimales"
        )
    if allow_zero:
        if value < 0:
            raise ValidationError(f"{field_name} no puede ser negativo")
    elif value <= 0:
        raise ValidationError(f"{field_name} debe ser mayor que cero")
    return value


@dataclass(frozen=True)
class Product:
    id: int
    barcode: str
    name: str
    price_crc: int
    cost_crc: int
    image_url: str | None
    active: bool
    updated_at: str
    stock_qty: int = 0
    is_favorite: bool = False
    favorite_order: int | None = None


@dataclass(frozen=True)
class PaymentMethod:
    code: str
    label: str
    requires_customer: bool
    enabled: bool


@dataclass(frozen=True)
class Customer:
    id: int
    name: str
    phone: str
    credit_limit_crc: int
    balance_crc: int
    notes: str
    is_active: bool
    created_at: str


@dataclass(frozen=True)
class Sale:
    id: int
    created_at: str
    subtotal_crc: int
    total_crc: int
    customer_id: int | None
    status: str


@dataclass(frozen=True)
class SalePayment:
    id: int
    sale_id: int
    payment_method_code: str
    amount_crc: int
    reference: str | None


@dataclass(frozen=True)
class SaleItemSnapshot:
    barcode: str
    name: str
    qty: int
    unit_price_crc: int


@dataclass(frozen=True)
class CreditLedgerEntry:
    id: int
    customer_id: int
    sale_id: int | None
    entry_type: str
    payment_method_code: str | None
    amount_crc: int
    created_at: str


@dataclass(frozen=True)
class PaymentLineInput:
    payment_method_code: str
    amount_crc: int
    reference: str | None = None


@dataclass(frozen=True)
class CreditLimitStatus:
    customer_id: int
    balance_crc: int
    credit_limit_crc: int
    charge_crc: int
    projected_balance_crc: int
    exceeded_by_crc: int

    @property
    def is_exceeded(self) -> bool:
        return self.exceeded_by_crc > 0
