"""FastAPI router for customers CRUD, credit ledger, and credit payments (abonos)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.core import (
    DEFAULT_DB_PATH,
    CreditLedgerEntry,
    CreditLedgerRepository,
    Customer,
    CustomerPhoneConflictError,
    CustomerRepository,
    EventBus,
    NotFoundError,
    ValidationError,
    connect,
)

ConnProvider = Callable[[], Iterator[sqlite3.Connection]]
EventBusProvider = Callable[[], EventBus]

_DEFAULT_EVENT_BUS = EventBus()


def _default_get_conn() -> Iterator[sqlite3.Connection]:
    conn = connect(DEFAULT_DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


def _default_get_event_bus() -> EventBus:
    return _DEFAULT_EVENT_BUS


class CreateCustomerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    phone: str = ""
    credit_limit_crc: StrictInt = Field(default=0, ge=0)
    notes: str = ""
    is_active: StrictBool = True


class UpdateCustomerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    phone: str | None = None
    credit_limit_crc: StrictInt | None = Field(default=None, ge=0)
    notes: str | None = None
    is_active: StrictBool | None = None


class RecordCreditPaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payment_method_code: str
    amount_crc: StrictInt = Field(gt=0)
    sale_id: StrictInt | None = None


def _customer_to_dict(customer: Customer) -> dict[str, Any]:
    return {
        "id": customer.id,
        "name": customer.name,
        "phone": customer.phone,
        "credit_limit_crc": customer.credit_limit_crc,
        "balance_crc": customer.balance_crc,
        "notes": customer.notes,
        "is_active": customer.is_active,
        "created_at": customer.created_at,
    }


def _ledger_entry_to_dict(entry: CreditLedgerEntry) -> dict[str, Any]:
    return {
        "id": entry.id,
        "customer_id": entry.customer_id,
        "sale_id": entry.sale_id,
        "entry_type": entry.entry_type,
        "payment_method_code": entry.payment_method_code,
        "amount_crc": entry.amount_crc,
        "created_at": entry.created_at,
    }


def create_customers_router(
    *,
    get_conn: ConnProvider = _default_get_conn,
    get_event_bus: EventBusProvider = _default_get_event_bus,
) -> APIRouter:
    """Create the /api/customers router with injectable connection and event bus providers."""
    api_router = APIRouter(prefix="/api/customers", tags=["customers"])

    @api_router.get("", status_code=status.HTTP_200_OK)
    def list_customers(
        q: str | None = Query(
            default=None, description="Buscar por nombre o teléfono"
        ),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        repo = CustomerRepository(conn)
        customers = (
            repo.search(q)
            if q is not None and q.strip() != ""
            else repo.list_all()
        )
        return [_customer_to_dict(customer) for customer in customers]

    @api_router.get("/{customer_id}", status_code=status.HTTP_200_OK)
    def get_customer(
        customer_id: int,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        repo = CustomerRepository(conn)
        customer = repo.get_by_id(customer_id)
        if customer is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Cliente {customer_id} no encontrado",
            )
        return _customer_to_dict(customer)

    @api_router.post("", status_code=status.HTTP_201_CREATED)
    def create_customer(
        payload: CreateCustomerRequest,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        repo = CustomerRepository(conn)
        try:
            created = repo.create(
                name=payload.name,
                phone=payload.phone,
                credit_limit_crc=payload.credit_limit_crc,
                notes=payload.notes,
                is_active=payload.is_active,
            )
        except CustomerPhoneConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": str(exc),
                    "customer_id": exc.customer_id,
                    "customer_name": exc.customer_name,
                    "phone": exc.phone,
                },
            ) from exc
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        return _customer_to_dict(created)

    @api_router.put("/{customer_id}", status_code=status.HTTP_200_OK)
    def update_customer(
        customer_id: int,
        payload: UpdateCustomerRequest,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        repo = CustomerRepository(conn)
        try:
            updated = repo.update(
                customer_id,
                name=payload.name,
                phone=payload.phone,
                credit_limit_crc=payload.credit_limit_crc,
                notes=payload.notes,
                is_active=payload.is_active,
            )
        except CustomerPhoneConflictError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": str(exc),
                    "customer_id": exc.customer_id,
                    "customer_name": exc.customer_name,
                    "phone": exc.phone,
                },
            ) from exc
        except NotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        return _customer_to_dict(updated)

    @api_router.delete("/{customer_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_customer(
        customer_id: int,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> Response:
        repo = CustomerRepository(conn)
        try:
            repo.delete(customer_id)
        except NotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"No se puede eliminar el cliente {customer_id} porque tiene ventas o movimientos en fiados",
            ) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @api_router.get("/{customer_id}/ledger", status_code=status.HTTP_200_OK)
    def get_customer_ledger(
        customer_id: int,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        customers = CustomerRepository(conn)
        if customers.get_by_id(customer_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Cliente {customer_id} no encontrado",
            )
        ledger = CreditLedgerRepository(conn)
        return [
            _ledger_entry_to_dict(entry)
            for entry in ledger.list_by_customer(customer_id)
        ]

    @api_router.post(
        "/{customer_id}/payments", status_code=status.HTTP_201_CREATED
    )
    def record_customer_payment(
        customer_id: int,
        payload: RecordCreditPaymentRequest,
        conn: sqlite3.Connection = Depends(get_conn),
        event_bus: EventBus = Depends(get_event_bus),
    ) -> dict[str, Any]:
        customers = CustomerRepository(conn)
        ledger = CreditLedgerRepository(conn, event_bus=event_bus)
        try:
            entry = ledger.record_payment(
                customer_id=customer_id,
                amount_crc=payload.amount_crc,
                payment_method_code=payload.payment_method_code,
                sale_id=payload.sale_id,
            )
        except NotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        updated_customer = customers.get_by_id(customer_id)
        assert updated_customer is not None
        return {
            "entry": _ledger_entry_to_dict(entry),
            "customer": _customer_to_dict(updated_customer),
        }

    return api_router


customers_router = create_customers_router()
