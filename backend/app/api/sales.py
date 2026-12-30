"""FastAPI routers for payment methods, sales creation, and JSON/text receipts."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date, datetime, time, timedelta, timezone
import sqlite3
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.core import (
    DEFAULT_DB_PATH,
    CreditLimitError,
    EventBus,
    NotFoundError,
    PaymentLineInput,
    PaymentMethod,
    PaymentMethodRepository,
    Sale,
    SaleItemInput,
    SalePayment,
    SaleRepository,
    SaleService,
    ValidationError,
    connect,
)

ConnProvider = Callable[[], Iterator[sqlite3.Connection]]
EventBusProvider = Callable[[], EventBus]

_DEFAULT_EVENT_BUS = EventBus()
_COSTA_RICA_TZ = ZoneInfo("America/Costa_Rica")


def _default_get_conn() -> Iterator[sqlite3.Connection]:
    conn = connect(DEFAULT_DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


def _default_get_event_bus() -> EventBus:
    return _DEFAULT_EVENT_BUS


class SaleItemPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: StrictInt = Field(gt=0)
    product_id: StrictInt | None = None
    barcode: str | None = None


class SalePaymentPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payment_method_code: str
    amount_crc: StrictInt = Field(gt=0)
    reference: str | None = None


class CreateSaleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subtotal_crc: StrictInt | None = None
    total_crc: StrictInt | None = None
    items: list[SaleItemPayload] | None = None
    payments: list[SalePaymentPayload] = Field(min_length=1)
    customer_id: StrictInt | None = None
    confirm_credit_override: StrictBool = False


def _payment_method_to_dict(method: PaymentMethod) -> dict[str, Any]:
    return {
        "code": method.code,
        "label": method.label,
        "requires_customer": method.requires_customer,
        "enabled": method.enabled,
    }


def _sale_payment_to_dict(payment: SalePayment) -> dict[str, Any]:
    return {
        "id": payment.id,
        "sale_id": payment.sale_id,
        "payment_method_code": payment.payment_method_code,
        "amount_crc": payment.amount_crc,
        "reference": payment.reference,
    }


def _sale_to_dict(
    sale: Sale, payments: tuple[SalePayment, ...]
) -> dict[str, Any]:
    return {
        "id": sale.id,
        "created_at": sale.created_at,
        "subtotal_crc": sale.subtotal_crc,
        "total_crc": sale.total_crc,
        "customer_id": sale.customer_id,
        "status": sale.status,
        "payments": [_sale_payment_to_dict(payment) for payment in payments],
    }


def _sale_date_bounds(
    from_date: date | None, to_date: date | None
) -> tuple[str | None, str | None]:
    if from_date is not None and to_date is None:
        to_date = from_date
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(
            status_code=422,
            detail="from_date no puede ser posterior a to_date",
        )

    start_utc = None
    if from_date is not None:
        start_utc = datetime.combine(
            from_date, time.min, tzinfo=_COSTA_RICA_TZ
        ).astimezone(timezone.utc).isoformat()

    end_utc = None
    if to_date is not None:
        try:
            day_after_to = to_date + timedelta(days=1)
        except OverflowError as exc:
            raise HTTPException(
                status_code=422,
                detail="to_date está fuera del rango admitido",
            ) from exc
        end_utc = datetime.combine(
            day_after_to, time.min, tzinfo=_COSTA_RICA_TZ
        ).astimezone(timezone.utc).isoformat()
    return start_utc, end_utc


def _local_created_at(created_at: str) -> datetime:
    parsed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(_COSTA_RICA_TZ)


def create_payment_methods_router(
    *,
    get_conn: ConnProvider = _default_get_conn,
) -> APIRouter:
    """Create the /api/payment-methods router."""
    api_router = APIRouter(prefix="/api/payment-methods", tags=["payment-methods"])

    @api_router.get("", status_code=status.HTTP_200_OK)
    def list_payment_methods(
        enabled_only: bool = Query(default=True),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        repo = PaymentMethodRepository(conn)
        methods = repo.list_enabled() if enabled_only else repo.list_all()
        return [_payment_method_to_dict(method) for method in methods]

    return api_router


def create_sales_router(
    *,
    get_conn: ConnProvider = _default_get_conn,
    get_event_bus: EventBusProvider = _default_get_event_bus,
) -> APIRouter:
    """Create the /api/sales router with injectable connection and event bus providers."""
    api_router = APIRouter(prefix="/api/sales", tags=["sales"])

    @api_router.post("", status_code=status.HTTP_201_CREATED)
    def create_sale(
        payload: CreateSaleRequest,
        conn: sqlite3.Connection = Depends(get_conn),
        event_bus: EventBus = Depends(get_event_bus),
    ) -> dict[str, Any]:
        service = SaleService(conn, event_bus=event_bus)
        item_inputs = (
            None
            if payload.items is None
            else [
                SaleItemInput(
                    quantity=item.quantity,
                    product_id=item.product_id,
                    barcode=item.barcode,
                )
                for item in payload.items
            ]
        )
        payment_inputs = [
            PaymentLineInput(
                payment_method_code=line.payment_method_code,
                amount_crc=line.amount_crc,
                reference=line.reference,
            )
            for line in payload.payments
        ]
        try:
            sale, saved_payments, receipt = service.create_sale(
                payments=payment_inputs,
                items=item_inputs,
                subtotal_crc=payload.subtotal_crc,
                total_crc=payload.total_crc,
                customer_id=payload.customer_id,
                confirm_credit_override=payload.confirm_credit_override,
            )
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        except NotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except CreditLimitError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": str(exc),
                    "customer_id": exc.customer_id,
                    "balance_crc": exc.balance_crc,
                    "credit_limit_crc": exc.credit_limit_crc,
                    "charge_crc": exc.charge_crc,
                    "exceeded_by_crc": exc.exceeded_by_crc,
                    "requires_confirmation": True,
                },
            ) from exc

        response = _sale_to_dict(sale, saved_payments)
        response["receipt"] = receipt.to_dict()
        return response

    @api_router.get("/summary", status_code=status.HTTP_200_OK)
    def sales_summary(
        from_date: date | None = Query(default=None),
        to_date: date | None = Query(default=None),
        include_items: bool = Query(default=False),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        created_from_utc, created_before_utc = _sale_date_bounds(
            from_date, to_date
        )
        repo = SaleRepository(conn)
        sale_rows, payment_rows, item_rows = repo.list_for_report(
            created_from_utc=created_from_utc,
            created_before_utc=created_before_utc,
            include_items=include_items,
        )

        by_method = {"cash_crc": 0, "sinpe_crc": 0, "credit_crc": 0}
        methods_by_sale: dict[int, list[str]] = {}
        for row in payment_rows:
            sale_id = int(row["sale_id"])
            method_code = str(row["payment_method_code"])
            methods = methods_by_sale.setdefault(sale_id, [])
            if method_code not in methods:
                methods.append(method_code)
            method_total = by_method.get(f"{method_code}_crc")
            if method_total is not None:
                by_method[f"{method_code}_crc"] = (
                    method_total + int(row["amount_crc"])
                )

        by_day_totals: dict[str, dict[str, int]] = {}
        total_crc = 0
        for row in sale_rows:
            total_crc += int(row["total_crc"])
            local_date = _local_created_at(str(row["created_at"])).date().isoformat()
            day = by_day_totals.setdefault(
                local_date, {"sales_count": 0, "total_crc": 0}
            )
            day["sales_count"] += 1
            day["total_crc"] += int(row["total_crc"])

        sales_count = len(sale_rows)
        avg_ticket_crc = (
            (total_crc + sales_count // 2) // sales_count if sales_count else 0
        )
        result: dict[str, Any] = {
            "summary": {
                "sales_count": sales_count,
                "total_crc": total_crc,
                "avg_ticket_crc": avg_ticket_crc,
                "by_payment_method": by_method,
                "by_day": [
                    {
                        "date": day,
                        "sales_count": totals["sales_count"],
                        "total_crc": totals["total_crc"],
                    }
                    for day, totals in sorted(by_day_totals.items())
                ],
            }
        }

        if include_items:
            items_by_sale: dict[int, list[dict[str, Any]]] = {}
            for row in item_rows:
                qty = int(row["qty"])
                unit_price_crc = int(row["unit_price_crc"])
                items_by_sale.setdefault(int(row["sale_id"]), []).append(
                    {
                        "barcode": str(row["barcode"]),
                        "name": str(row["name"]),
                        "qty": qty,
                        "unit_price_crc": unit_price_crc,
                        "line_total_crc": qty * unit_price_crc,
                    }
                )
            result["detail"] = [
                {
                    "sale_id": int(row["id"]),
                    "created_at": _local_created_at(
                        str(row["created_at"])
                    ).isoformat(),
                    "payment_method": " + ".join(
                        methods_by_sale.get(int(row["id"]), [])
                    ),
                    "customer_name": row["customer_name"],
                    "total_crc": int(row["total_crc"]),
                    "items": items_by_sale.get(int(row["id"]), []),
                }
                for row in sale_rows
            ]
        return result

    @api_router.get("", status_code=status.HTTP_200_OK)
    def list_sales(
        limit: int = Query(default=50, ge=1, le=200),
        from_date: date | None = Query(default=None),
        to_date: date | None = Query(default=None),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        created_from_utc, created_before_utc = _sale_date_bounds(
            from_date, to_date
        )
        repo = SaleRepository(conn)
        return [
            _sale_to_dict(sale, payments)
            for sale, payments in repo.list_recent(
                limit=limit,
                created_from_utc=created_from_utc,
                created_before_utc=created_before_utc,
            )
        ]

    @api_router.get("/{sale_id}", status_code=status.HTTP_200_OK)
    def get_sale(
        sale_id: int,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        repo = SaleRepository(conn)
        result = repo.get_by_id(sale_id)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Venta {sale_id} no encontrada",
            )
        sale, payments = result
        return _sale_to_dict(sale, payments)

    @api_router.get(
        "/{sale_id}/receipt",
        status_code=status.HTTP_200_OK,
        response_model=None,
    )
    def get_sale_receipt(
        sale_id: int,
        output_format: Literal["json", "text"] = Query(default="json", alias="format"),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any] | PlainTextResponse:
        service = SaleService(conn)
        receipt = service.get_receipt(sale_id)
        if receipt is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Venta {sale_id} no encontrada",
            )
        if output_format == "text":
            return PlainTextResponse(
                content=receipt.summary_text,
                media_type="text/plain; charset=utf-8",
            )
        return receipt.to_dict()

    return api_router


payment_methods_router = create_payment_methods_router()
sales_router = create_sales_router()
