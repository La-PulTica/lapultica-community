"""Transactional sales orchestration and JSON/text receipt generation for La PulTica."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import sqlite3
from typing import Any

from .events import EventBus
from .models import (
    NotFoundError,
    PaymentLineInput,
    Product,
    Sale,
    SaleItemSnapshot,
    SalePayment,
    ValidationError,
    require_crc_int,
)
from .repositories import (
    CustomerRepository,
    PaymentMethodRepository,
    ProductRepository,
    SaleRepository,
)

DEFAULT_STORE_NAME = "La PulTica"


def format_crc(amount_crc: int) -> str:
    """Format an integer colón amount without decimals for human-readable receipts."""
    return f"₡{amount_crc:,}"


@dataclass(frozen=True)
class SaleItemInput:
    """Transient checkout line used to compute integer CRC totals and receipts."""

    quantity: int
    product_id: int | None = None
    barcode: str | None = None


@dataclass(frozen=True)
class ReceiptItem:
    """Resolved product line included in a transient checkout receipt."""

    product_id: int
    barcode: str
    name: str
    unit_price_crc: int
    quantity: int
    line_total_crc: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "barcode": self.barcode,
            "name": self.name,
            "unit_price_crc": self.unit_price_crc,
            "quantity": self.quantity,
            "line_total_crc": self.line_total_crc,
        }


@dataclass(frozen=True)
class ReceiptPayment:
    """Payment line enriched with its human-readable method label."""

    id: int
    payment_method_code: str
    label: str
    amount_crc: int
    reference: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "payment_method_code": self.payment_method_code,
            "label": self.label,
            "amount_crc": self.amount_crc,
            "reference": self.reference,
        }


@dataclass(frozen=True)
class SaleReceipt:
    """Structured receipt JSON and plain-text summary generated for a sale."""

    sale_id: int
    store_name: str
    currency: str
    created_at: str
    status: str
    customer_id: int | None
    customer_name: str | None
    items: tuple[ReceiptItem, ...]
    subtotal_crc: int
    total_crc: int
    payments: tuple[ReceiptPayment, ...]
    summary_text: str

    def to_dict(self) -> dict[str, Any]:
        customer_payload: dict[str, Any] | None = None
        if self.customer_id is not None:
            customer_payload = {
                "id": self.customer_id,
                "name": self.customer_name,
            }
        return {
            "sale_id": self.sale_id,
            "store_name": self.store_name,
            "currency": self.currency,
            "created_at": self.created_at,
            "status": self.status,
            "customer": customer_payload,
            "items": [item.to_dict() for item in self.items],
            "subtotal_crc": self.subtotal_crc,
            "total_crc": self.total_crc,
            "payments": [payment.to_dict() for payment in self.payments],
            "summary_text": self.summary_text,
        }


def _render_summary_text(
    *,
    store_name: str,
    sale_id: int,
    created_at: str,
    customer_name: str | None,
    items: Sequence[ReceiptItem],
    subtotal_crc: int,
    total_crc: int,
    payments: Sequence[ReceiptPayment],
) -> str:
    lines = [
        store_name,
        f"Tiquete #{sale_id}",
        f"Fecha: {created_at}",
    ]
    if customer_name:
        lines.append(f"Cliente: {customer_name}")
    if items:
        lines.append("---")
        for item in items:
            lines.append(
                f"{item.quantity} x {item.name} ({format_crc(item.unit_price_crc)}) = {format_crc(item.line_total_crc)}"
            )
    lines.append("---")
    lines.append(f"Subtotal: {format_crc(subtotal_crc)}")
    lines.append(f"Total: {format_crc(total_crc)}")
    lines.append("Pagos:")
    for payment in payments:
        suffix = f" (Ref: {payment.reference})" if payment.reference else ""
        lines.append(f"- {payment.label}: {format_crc(payment.amount_crc)}{suffix}")
    return "\n".join(lines)


class SaleService:
    """High-level transactional sales service decoupled from HTTP/API layers."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        event_bus: EventBus | None = None,
        *,
        store_name: str = DEFAULT_STORE_NAME,
    ) -> None:
        self._conn = conn
        self._event_bus = event_bus
        self._store_name = store_name
        self._products = ProductRepository(conn)
        self._payment_methods = PaymentMethodRepository(conn)
        self._customers = CustomerRepository(conn)
        self._sales = SaleRepository(conn, event_bus=event_bus)

    def _resolve_product(self, item: SaleItemInput) -> Product:
        has_id = item.product_id is not None
        has_barcode = item.barcode is not None and item.barcode.strip() != ""
        if has_id == has_barcode:
            raise ValidationError(
                "Cada item debe indicar exactamente product_id o barcode"
            )
        if has_id:
            assert item.product_id is not None
            if isinstance(item.product_id, bool) or not isinstance(
                item.product_id, int
            ):
                raise ValidationError("product_id debe ser un entero")
            product = self._products.get_by_id(item.product_id)
            if product is None:
                raise NotFoundError(f"Producto {item.product_id} no encontrado")
        else:
            assert item.barcode is not None
            clean_barcode = item.barcode.strip()
            product = self._products.get_by_barcode(clean_barcode)
            if product is None:
                raise NotFoundError(
                    f"Producto con barcode '{clean_barcode}' no encontrado"
                )
        if not product.active:
            raise ValidationError(f"El producto '{product.name}' está inactivo")
        return product

    def _resolve_items(
        self, items: Sequence[SaleItemInput]
    ) -> tuple[tuple[ReceiptItem, ...], int]:
        if not items:
            raise ValidationError("items no puede estar vacío si se envía")
        resolved: list[ReceiptItem] = []
        subtotal_crc = 0
        for item in items:
            quantity = require_crc_int(item.quantity, "item.quantity")
            assert quantity is not None
            product = self._resolve_product(item)
            line_total_crc = product.price_crc * quantity
            subtotal_crc += line_total_crc
            resolved.append(
                ReceiptItem(
                    product_id=product.id,
                    barcode=product.barcode,
                    name=product.name,
                    unit_price_crc=product.price_crc,
                    quantity=quantity,
                    line_total_crc=line_total_crc,
                )
            )
        return tuple(resolved), subtotal_crc

    def build_receipt(
        self,
        sale: Sale,
        payments: Sequence[SalePayment],
        *,
        items: Sequence[ReceiptItem] = (),
    ) -> SaleReceipt:
        """Build a JSON-serializable receipt and text summary for a persisted sale."""
        method_labels = {
            method.code: method.label for method in self._payment_methods.list_all()
        }
        receipt_payments = tuple(
            ReceiptPayment(
                id=payment.id,
                payment_method_code=payment.payment_method_code,
                label=method_labels.get(
                    payment.payment_method_code, payment.payment_method_code
                ),
                amount_crc=payment.amount_crc,
                reference=payment.reference,
            )
            for payment in payments
        )
        customer_name: str | None = None
        if sale.customer_id is not None:
            customer = self._customers.get_by_id(sale.customer_id)
            customer_name = None if customer is None else customer.name

        summary_text = _render_summary_text(
            store_name=self._store_name,
            sale_id=sale.id,
            created_at=sale.created_at,
            customer_name=customer_name,
            items=items,
            subtotal_crc=sale.subtotal_crc,
            total_crc=sale.total_crc,
            payments=receipt_payments,
        )
        return SaleReceipt(
            sale_id=sale.id,
            store_name=self._store_name,
            currency="CRC",
            created_at=sale.created_at,
            status=sale.status,
            customer_id=sale.customer_id,
            customer_name=customer_name,
            items=tuple(items),
            subtotal_crc=sale.subtotal_crc,
            total_crc=sale.total_crc,
            payments=receipt_payments,
            summary_text=summary_text,
        )

    def create_sale(
        self,
        *,
        payments: Sequence[PaymentLineInput],
        items: Sequence[SaleItemInput] | None = None,
        subtotal_crc: int | None = None,
        total_crc: int | None = None,
        customer_id: int | None = None,
        status: str = "completed",
        confirm_credit_override: bool = False,
        created_at: str | None = None,
    ) -> tuple[Sale, tuple[SalePayment, ...], SaleReceipt]:
        """Validate, persist atomically, emit SaleCompleted, and return sale + receipt."""
        resolved_items: tuple[ReceiptItem, ...] = ()
        if items is not None:
            resolved_items, computed_subtotal = self._resolve_items(items)
            if subtotal_crc is not None:
                provided_subtotal = require_crc_int(
                    subtotal_crc, "subtotal_crc", allow_zero=True
                )
                if provided_subtotal != computed_subtotal:
                    raise ValidationError(
                        f"subtotal_crc ({provided_subtotal} CRC) no coincide con la suma de items ({computed_subtotal} CRC)"
                    )
            effective_subtotal = computed_subtotal
            if total_crc is not None:
                provided_total = require_crc_int(total_crc, "total_crc")
                if provided_total != computed_subtotal:
                    raise ValidationError(
                        f"total_crc ({provided_total} CRC) no coincide con la suma de items ({computed_subtotal} CRC)"
                    )
            effective_total = computed_subtotal
        else:
            if subtotal_crc is None or total_crc is None:
                raise ValidationError(
                    "Debe enviar items o los montos enteros subtotal_crc y total_crc"
                )
            effective_subtotal = subtotal_crc
            effective_total = total_crc

        sale, saved_payments = self._sales.create_sale(
            subtotal_crc=effective_subtotal,
            total_crc=effective_total,
            payments=payments,
            items=tuple(
                SaleItemSnapshot(
                    barcode=item.barcode,
                    name=item.name,
                    qty=item.quantity,
                    unit_price_crc=item.unit_price_crc,
                )
                for item in resolved_items
            ),
            customer_id=customer_id,
            status=status,
            confirm_credit_override=confirm_credit_override,
            created_at=created_at,
        )
        receipt = self.build_receipt(sale, saved_payments, items=resolved_items)
        return sale, saved_payments, receipt

    def get_receipt(self, sale_id: int) -> SaleReceipt | None:
        """Load a persisted sale and build its JSON receipt."""
        result = self._sales.get_by_id(sale_id)
        if result is None:
            return None
        sale, payments = result
        return self.build_receipt(sale, payments)
