"""SQLite repositories for La PulTica core entities and business rules."""

from __future__ import annotations

from collections.abc import Sequence
import sqlite3

from .events import CreditLimitExceeded, EventBus, SaleCompleted
from .models import (
    CREDIT_PAYMENT_METHODS,
    CreditLedgerEntry,
    CreditLimitError,
    CreditLimitStatus,
    Customer,
    CustomerPhoneConflictError,
    NotFoundError,
    PaymentLineInput,
    PaymentMethod,
    Product,
    Sale,
    SaleItemSnapshot,
    SalePayment,
    ValidationError,
    require_crc_int,
    utc_now_iso,
)


def _row_to_product(row: sqlite3.Row) -> Product:
    return Product(
        id=int(row["id"]),
        barcode=str(row["barcode"]),
        name=str(row["name"]),
        price_crc=int(row["price_crc"]),
        cost_crc=int(row["cost_crc"]),
        image_url=row["image_url"],
        active=bool(row["active"]),
        updated_at=str(row["updated_at"]),
        stock_qty=int(row["stock_qty"]),
        is_favorite=bool(row["is_favorite"]),
        favorite_order=(
            None if row["favorite_order"] is None else int(row["favorite_order"])
        ),
    )


def _row_to_payment_method(row: sqlite3.Row) -> PaymentMethod:
    return PaymentMethod(
        code=str(row["code"]),
        label=str(row["label"]),
        requires_customer=bool(row["requires_customer"]),
        enabled=bool(row["enabled"]),
    )


def _row_to_customer(row: sqlite3.Row) -> Customer:
    return Customer(
        id=int(row["id"]),
        name=str(row["name"]),
        phone=str(row["phone"]),
        credit_limit_crc=int(row["credit_limit_crc"]),
        balance_crc=int(row["balance_crc"]),
        notes=str(row["notes"]),
        is_active=bool(row["is_active"]),
        created_at=str(row["created_at"]),
    )


def _row_to_sale(row: sqlite3.Row) -> Sale:
    return Sale(
        id=int(row["id"]),
        created_at=str(row["created_at"]),
        subtotal_crc=int(row["subtotal_crc"]),
        total_crc=int(row["total_crc"]),
        customer_id=None if row["customer_id"] is None else int(row["customer_id"]),
        status=str(row["status"]),
    )


def _row_to_sale_payment(row: sqlite3.Row) -> SalePayment:
    return SalePayment(
        id=int(row["id"]),
        sale_id=int(row["sale_id"]),
        payment_method_code=str(row["payment_method_code"]),
        amount_crc=int(row["amount_crc"]),
        reference=row["reference"],
    )


def _row_to_ledger_entry(row: sqlite3.Row) -> CreditLedgerEntry:
    return CreditLedgerEntry(
        id=int(row["id"]),
        customer_id=int(row["customer_id"]),
        sale_id=None if row["sale_id"] is None else int(row["sale_id"]),
        entry_type=str(row["entry_type"]),
        payment_method_code=row["payment_method_code"],
        amount_crc=int(row["amount_crc"]),
        created_at=str(row["created_at"]),
    )


def _row_to_sale_item_snapshot(row: sqlite3.Row) -> SaleItemSnapshot:
    return SaleItemSnapshot(
        barcode=str(row["barcode"]),
        name=str(row["name"]),
        qty=int(row["qty"]),
        unit_price_crc=int(row["unit_price_crc"]),
    )


def _normalize_phone(phone: str) -> str:
    digits = "".join(character for character in phone if "0" <= character <= "9")
    if len(digits) == 11 and digits.startswith("506"):
        return digits[3:]
    return digits


class PaymentMethodRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def list_all(self) -> list[PaymentMethod]:
        rows = self._conn.execute(
            "SELECT code, label, requires_customer, enabled FROM payment_methods ORDER BY rowid"
        ).fetchall()
        return [_row_to_payment_method(row) for row in rows]

    def list_enabled(self) -> list[PaymentMethod]:
        rows = self._conn.execute(
            """
            SELECT code, label, requires_customer, enabled
            FROM payment_methods
            WHERE enabled = 1
            ORDER BY rowid
            """
        ).fetchall()
        return [_row_to_payment_method(row) for row in rows]

    def get_by_code(self, code: str) -> PaymentMethod | None:
        row = self._conn.execute(
            """
            SELECT code, label, requires_customer, enabled
            FROM payment_methods
            WHERE code = ?
            """,
            (code,),
        ).fetchone()
        return None if row is None else _row_to_payment_method(row)


class ProductRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def create(
        self,
        *,
        barcode: str,
        name: str,
        price_crc: int,
        cost_crc: int = 0,
        image_url: str | None = None,
        active: bool = True,
        stock_qty: int = 0,
        is_favorite: bool = False,
        favorite_order: int | None = None,
        updated_at: str | None = None,
        commit: bool = True,
    ) -> Product:
        clean_barcode = barcode.strip()
        clean_name = name.strip()
        if not clean_barcode:
            raise ValidationError("barcode no puede estar vacío")
        if not clean_name:
            raise ValidationError("name no puede estar vacío")
        validated_price = require_crc_int(price_crc, "price_crc")
        validated_cost = require_crc_int(cost_crc, "cost_crc", allow_zero=True)
        validated_stock = require_crc_int(stock_qty, "stock_qty", allow_zero=True)
        if type(active) is not bool or type(is_favorite) is not bool:
            raise ValidationError("active e is_favorite deben ser booleanos")
        validated_favorite_order = (
            None
            if favorite_order is None
            else require_crc_int(
                favorite_order, "favorite_order", allow_zero=True
            )
        )
        timestamp = updated_at or utc_now_iso()

        def _insert() -> int:
            cursor = self._conn.execute(
                """
                INSERT INTO products (
                    barcode, name, price_crc, cost_crc, stock_qty, is_favorite,
                    favorite_order, image_url, active, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_barcode,
                    clean_name,
                    validated_price,
                    validated_cost,
                    validated_stock,
                    int(is_favorite),
                    validated_favorite_order,
                    image_url,
                    int(active),
                    timestamp,
                ),
            )
            return int(cursor.lastrowid)

        if commit:
            with self._conn:
                product_id = _insert()
        else:
            product_id = _insert()

        row = self._conn.execute(
            "SELECT * FROM products WHERE id = ?", (product_id,)
        ).fetchone()
        assert row is not None
        return _row_to_product(row)

    def update_catalog_entry(
        self,
        product_id: int,
        *,
        name: str,
        price_crc: int,
        cost_crc: int | None = None,
        update_cost: bool = True,
        barcode: str | None = None,
        stock_qty: int | None = None,
        active: bool | None = None,
        is_favorite: bool | None = None,
        favorite_order: int | None = None,
        update_favorite_order: bool = False,
        updated_at: str | None = None,
        commit: bool = True,
    ) -> Product:
        """Update editable inventory fields without modifying the product image."""
        clean_name = name.strip()
        if not clean_name:
            raise ValidationError("name no puede estar vacío")
        validated_price = require_crc_int(price_crc, "price_crc")
        validated_cost = (
            require_crc_int(cost_crc, "cost_crc", allow_zero=True)
            if update_cost
            else None
        )
        existing = self.get_by_id(product_id)
        if existing is None:
            raise NotFoundError(f"Producto {product_id} no encontrado")
        clean_barcode = existing.barcode if barcode is None else barcode.strip()
        if not clean_barcode:
            raise ValidationError("barcode no puede estar vacío")
        clean_stock = (
            existing.stock_qty
            if stock_qty is None
            else require_crc_int(stock_qty, "stock_qty", allow_zero=True)
        )
        clean_active = existing.active if active is None else active
        clean_favorite = (
            existing.is_favorite if is_favorite is None else is_favorite
        )
        if type(clean_active) is not bool or type(clean_favorite) is not bool:
            raise ValidationError("active e is_favorite deben ser booleanos")
        if not clean_favorite:
            clean_favorite_order = None
        elif update_favorite_order:
            clean_favorite_order = favorite_order
        else:
            clean_favorite_order = (
                existing.favorite_order
                if favorite_order is None
                else favorite_order
            )
        if clean_favorite_order is not None:
            clean_favorite_order = require_crc_int(
                clean_favorite_order, "favorite_order", allow_zero=True
            )
        timestamp = updated_at or utc_now_iso()

        def _update() -> int:
            if update_cost:
                cursor = self._conn.execute(
                    """
                    UPDATE products
                    SET barcode = ?, name = ?, price_crc = ?, cost_crc = ?,
                        stock_qty = ?, active = ?, is_favorite = ?,
                        favorite_order = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        clean_barcode,
                        clean_name,
                        validated_price,
                        validated_cost,
                        clean_stock,
                        int(clean_active),
                        int(clean_favorite),
                        clean_favorite_order,
                        timestamp,
                        product_id,
                    ),
                )
            else:
                cursor = self._conn.execute(
                    """
                    UPDATE products
                    SET barcode = ?, name = ?, price_crc = ?, stock_qty = ?,
                        active = ?, is_favorite = ?, favorite_order = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        clean_barcode,
                        clean_name,
                        validated_price,
                        clean_stock,
                        int(clean_active),
                        int(clean_favorite),
                        clean_favorite_order,
                        timestamp,
                        product_id,
                    ),
                )
            return int(cursor.rowcount)

        if commit:
            with self._conn:
                affected = _update()
        else:
            affected = _update()

        if affected == 0:
            raise NotFoundError(f"Producto {product_id} no encontrado")

        row = self._conn.execute(
            "SELECT * FROM products WHERE id = ?", (product_id,)
        ).fetchone()
        assert row is not None
        return _row_to_product(row)

    def update_image_url(
        self,
        product_id: int,
        image_url: str | None,
        *,
        updated_at: str | None = None,
        commit: bool = True,
    ) -> Product:
        """Update only a product's image_url and updated_at timestamp."""
        clean_url = None if image_url is None else image_url.strip()
        if clean_url == "":
            raise ValidationError("image_url no puede ser una cadena vacía")
        timestamp = updated_at or utc_now_iso()

        def _update() -> int:
            cursor = self._conn.execute(
                """
                UPDATE products
                SET image_url = ?, updated_at = ?
                WHERE id = ?
                """,
                (clean_url, timestamp, product_id),
            )
            return int(cursor.rowcount)

        if commit:
            with self._conn:
                affected = _update()
        else:
            affected = _update()

        if affected == 0:
            raise NotFoundError(f"Producto {product_id} no encontrado")

        row = self._conn.execute(
            "SELECT * FROM products WHERE id = ?", (product_id,)
        ).fetchone()
        assert row is not None
        return _row_to_product(row)

    def get_by_id(self, product_id: int) -> Product | None:
        row = self._conn.execute(
            "SELECT * FROM products WHERE id = ?", (product_id,)
        ).fetchone()
        return None if row is None else _row_to_product(row)

    def get_by_barcode(self, barcode: str) -> Product | None:
        row = self._conn.execute(
            "SELECT * FROM products WHERE barcode = ?", (barcode.strip(),)
        ).fetchone()
        return None if row is None else _row_to_product(row)

    def list_all(self, *, active_only: bool = False) -> list[Product]:
        if active_only:
            rows = self._conn.execute(
                "SELECT * FROM products WHERE active = 1 ORDER BY name"
            ).fetchall()
        else:
            rows = self._conn.execute("SELECT * FROM products ORDER BY name").fetchall()
        return [_row_to_product(row) for row in rows]

    def list_favorites(self) -> list[Product]:
        rows = self._conn.execute(
            """
            SELECT * FROM products
            WHERE active = 1 AND is_favorite = 1
            ORDER BY favorite_order IS NULL, favorite_order, name, id
            """
        ).fetchall()
        return [_row_to_product(row) for row in rows]

    def search(self, query: str, *, active_only: bool = True) -> list[Product]:
        """Search products by exact barcode or partial barcode/name match."""
        clean_query = query.strip()
        if not clean_query:
            return self.list_all(active_only=active_only)
        escaped = (
            clean_query.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        pattern = f"%{escaped}%"
        if active_only:
            rows = self._conn.execute(
                """
                SELECT * FROM products
                WHERE active = 1
                  AND (barcode = ? OR barcode LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\')
                ORDER BY CASE WHEN barcode = ? THEN 0 ELSE 1 END, name
                """,
                (clean_query, pattern, pattern, clean_query),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT * FROM products
                WHERE barcode = ? OR barcode LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\'
                ORDER BY CASE WHEN barcode = ? THEN 0 ELSE 1 END, name
                """,
                (clean_query, pattern, pattern, clean_query),
            ).fetchall()
        return [_row_to_product(row) for row in rows]


class CustomerRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def _raise_phone_conflict(
        self, phone: str, *, exclude_customer_id: int | None = None
    ) -> None:
        normalized_phone = _normalize_phone(phone)
        if not normalized_phone:
            raise ValidationError("phone debe contener al menos un dígito")
        rows = self._conn.execute(
            "SELECT id, name, phone FROM customers ORDER BY id"
        ).fetchall()
        for row in rows:
            customer_id = int(row["id"])
            if customer_id == exclude_customer_id:
                continue
            existing_phone = str(row["phone"])
            normalized_existing = _normalize_phone(existing_phone)
            if normalized_existing and normalized_existing == normalized_phone:
                raise CustomerPhoneConflictError(
                    customer_id=customer_id,
                    customer_name=str(row["name"]),
                    phone=existing_phone,
                )

    def create(
        self,
        *,
        name: str,
        phone: str,
        credit_limit_crc: int = 0,
        balance_crc: int = 0,
        notes: str = "",
        is_active: bool = True,
    ) -> Customer:
        clean_name = name.strip()
        clean_phone = phone.strip()
        clean_notes = notes.strip()
        if not clean_name:
            raise ValidationError("name no puede estar vacío")
        if type(is_active) is not bool:
            raise ValidationError("is_active debe ser un booleano")
        validated_limit = require_crc_int(
            credit_limit_crc, "credit_limit_crc", allow_zero=True
        )
        validated_balance = require_crc_int(balance_crc, "balance_crc", allow_zero=True)
        created_at = utc_now_iso()

        with self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            if clean_phone:
                self._raise_phone_conflict(clean_phone)
            cursor = self._conn.execute(
                """
                INSERT INTO customers (
                    name, phone, credit_limit_crc, balance_crc,
                    notes, is_active, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_name,
                    clean_phone,
                    validated_limit,
                    validated_balance,
                    clean_notes,
                    int(is_active),
                    created_at,
                ),
            )
            customer_id = int(cursor.lastrowid)
        row = self._conn.execute(
            "SELECT * FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
        assert row is not None
        return _row_to_customer(row)

    def get_by_id(self, customer_id: int) -> Customer | None:
        row = self._conn.execute(
            "SELECT * FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
        return None if row is None else _row_to_customer(row)

    def list_all(self) -> list[Customer]:
        rows = self._conn.execute("SELECT * FROM customers ORDER BY name").fetchall()
        return [_row_to_customer(row) for row in rows]

    def search(self, query: str) -> list[Customer]:
        """Search customers by partial name or phone match."""
        clean_query = query.strip()
        if not clean_query:
            return self.list_all()
        escaped = (
            clean_query.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        pattern = f"%{escaped}%"
        rows = self._conn.execute(
            """
            SELECT * FROM customers
            WHERE name LIKE ? ESCAPE '\\' OR phone LIKE ? ESCAPE '\\'
            ORDER BY name
            """,
            (pattern, pattern),
        ).fetchall()
        return [_row_to_customer(row) for row in rows]

    def update(
        self,
        customer_id: int,
        *,
        name: str | None = None,
        phone: str | None = None,
        credit_limit_crc: int | None = None,
        notes: str | None = None,
        is_active: bool | None = None,
    ) -> Customer:
        """Update editable customer fields without altering ledger-backed balance_crc."""
        existing = self.get_by_id(customer_id)
        if existing is None:
            raise NotFoundError(f"Cliente {customer_id} no encontrado")

        new_name = existing.name if name is None else name.strip()
        new_phone = existing.phone if phone is None else phone.strip()
        if not new_name:
            raise ValidationError("name no puede estar vacío")
        new_limit = (
            existing.credit_limit_crc
            if credit_limit_crc is None
            else require_crc_int(
                credit_limit_crc, "credit_limit_crc", allow_zero=True
            )
        )
        new_notes = existing.notes if notes is None else notes.strip()
        new_is_active = existing.is_active if is_active is None else is_active
        if type(new_is_active) is not bool:
            raise ValidationError("is_active debe ser un booleano")

        with self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            if new_phone:
                self._raise_phone_conflict(new_phone, exclude_customer_id=customer_id)
            self._conn.execute(
                """
                UPDATE customers
                SET name = ?, phone = ?, credit_limit_crc = ?, notes = ?, is_active = ?
                WHERE id = ?
                """,
                (
                    new_name,
                    new_phone,
                    new_limit,
                    new_notes,
                    int(new_is_active),
                    customer_id,
                ),
            )

        updated = self.get_by_id(customer_id)
        assert updated is not None
        return updated

    def delete(self, customer_id: int) -> None:
        """Delete a customer that has no associated sales or credit ledger entries."""
        with self._conn:
            cursor = self._conn.execute(
                "DELETE FROM customers WHERE id = ?", (customer_id,)
            )
            if cursor.rowcount == 0:
                raise NotFoundError(f"Cliente {customer_id} no encontrado")

    def evaluate_credit_limit(
        self, customer_id: int, charge_crc: int
    ) -> CreditLimitStatus:
        validated_charge = require_crc_int(charge_crc, "charge_crc")
        assert validated_charge is not None
        customer = self.get_by_id(customer_id)
        if customer is None:
            raise NotFoundError(f"Cliente {customer_id} no encontrado")
        projected = customer.balance_crc + validated_charge
        exceeded_by = max(0, projected - customer.credit_limit_crc)
        return CreditLimitStatus(
            customer_id=customer.id,
            balance_crc=customer.balance_crc,
            credit_limit_crc=customer.credit_limit_crc,
            charge_crc=validated_charge,
            projected_balance_crc=projected,
            exceeded_by_crc=exceeded_by,
        )


class CreditLedgerRepository:
    def __init__(
        self, conn: sqlite3.Connection, event_bus: EventBus | None = None
    ) -> None:
        self._conn = conn
        self._customers = CustomerRepository(conn)
        self._event_bus = event_bus

    def record_charge(
        self,
        *,
        customer_id: int,
        amount_crc: int,
        sale_id: int | None = None,
        payment_method_code: str | None = "credit",
        confirm_limit_override: bool = False,
        created_at: str | None = None,
    ) -> CreditLedgerEntry:
        validated_amount = require_crc_int(amount_crc, "amount_crc")
        assert validated_amount is not None
        limit_status = self._customers.evaluate_credit_limit(
            customer_id, validated_amount
        )

        if limit_status.is_exceeded and not confirm_limit_override:
            if self._event_bus is not None:
                self._event_bus.publish(
                    CreditLimitExceeded(
                        customer_id=limit_status.customer_id,
                        balance_crc=limit_status.balance_crc,
                        credit_limit_crc=limit_status.credit_limit_crc,
                        charge_crc=limit_status.charge_crc,
                        exceeded_by_crc=limit_status.exceeded_by_crc,
                        sale_id=sale_id,
                        confirmed=False,
                    )
                )
            raise CreditLimitError(
                customer_id=limit_status.customer_id,
                balance_crc=limit_status.balance_crc,
                credit_limit_crc=limit_status.credit_limit_crc,
                charge_crc=limit_status.charge_crc,
                exceeded_by_crc=limit_status.exceeded_by_crc,
            )

        timestamp = created_at or utc_now_iso()
        with self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO credit_ledger (
                    customer_id, sale_id, entry_type, payment_method_code, amount_crc, created_at
                )
                VALUES (?, ?, 'charge', ?, ?, ?)
                """,
                (customer_id, sale_id, payment_method_code, validated_amount, timestamp),
            )
            entry_id = int(cursor.lastrowid)
            self._conn.execute(
                "UPDATE customers SET balance_crc = balance_crc + ? WHERE id = ?",
                (validated_amount, customer_id),
            )

        if limit_status.is_exceeded and self._event_bus is not None:
            self._event_bus.publish(
                CreditLimitExceeded(
                    customer_id=limit_status.customer_id,
                    balance_crc=limit_status.balance_crc,
                    credit_limit_crc=limit_status.credit_limit_crc,
                    charge_crc=limit_status.charge_crc,
                    exceeded_by_crc=limit_status.exceeded_by_crc,
                    sale_id=sale_id,
                    confirmed=True,
                )
            )

        row = self._conn.execute(
            "SELECT * FROM credit_ledger WHERE id = ?", (entry_id,)
        ).fetchone()
        assert row is not None
        return _row_to_ledger_entry(row)

    def record_payment(
        self,
        *,
        customer_id: int,
        amount_crc: int,
        payment_method_code: str,
        sale_id: int | None = None,
        created_at: str | None = None,
    ) -> CreditLedgerEntry:
        validated_amount = require_crc_int(amount_crc, "amount_crc")
        assert validated_amount is not None
        if payment_method_code not in CREDIT_PAYMENT_METHODS:
            raise ValidationError(
                f"Los abonos requieren payment_method_code en {CREDIT_PAYMENT_METHODS}"
            )

        customer = self._customers.get_by_id(customer_id)
        if customer is None:
            raise NotFoundError(f"Cliente {customer_id} no encontrado")
        if validated_amount > customer.balance_crc:
            raise ValidationError(
                f"El abono ({validated_amount} CRC) supera el saldo pendiente ({customer.balance_crc} CRC)"
            )

        timestamp = created_at or utc_now_iso()
        with self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO credit_ledger (
                    customer_id, sale_id, entry_type, payment_method_code, amount_crc, created_at
                )
                VALUES (?, ?, 'payment', ?, ?, ?)
                """,
                (customer_id, sale_id, payment_method_code, validated_amount, timestamp),
            )
            entry_id = int(cursor.lastrowid)
            self._conn.execute(
                "UPDATE customers SET balance_crc = balance_crc - ? WHERE id = ?",
                (validated_amount, customer_id),
            )

        row = self._conn.execute(
            "SELECT * FROM credit_ledger WHERE id = ?", (entry_id,)
        ).fetchone()
        assert row is not None
        return _row_to_ledger_entry(row)

    def list_by_customer(self, customer_id: int) -> list[CreditLedgerEntry]:
        rows = self._conn.execute(
            """
            SELECT * FROM credit_ledger
            WHERE customer_id = ?
            ORDER BY id
            """,
            (customer_id,),
        ).fetchall()
        return [_row_to_ledger_entry(row) for row in rows]


class SaleRepository:
    def __init__(
        self, conn: sqlite3.Connection, event_bus: EventBus | None = None
    ) -> None:
        self._conn = conn
        self._payment_methods = PaymentMethodRepository(conn)
        self._customers = CustomerRepository(conn)
        self._event_bus = event_bus

    def create_sale(
        self,
        *,
        subtotal_crc: int,
        total_crc: int,
        payments: Sequence[PaymentLineInput],
        items: Sequence[SaleItemSnapshot] = (),
        customer_id: int | None = None,
        status: str = "completed",
        confirm_credit_override: bool = False,
        created_at: str | None = None,
    ) -> tuple[Sale, tuple[SalePayment, ...]]:
        if type(confirm_credit_override) is not bool:
            raise ValidationError(
                "confirm_credit_override debe ser un booleano (true o false)"
            )

        validated_subtotal = require_crc_int(
            subtotal_crc, "subtotal_crc", allow_zero=True
        )
        validated_total = require_crc_int(total_crc, "total_crc")
        assert validated_subtotal is not None and validated_total is not None

        clean_status = status.strip()
        if not clean_status:
            raise ValidationError("status no puede estar vacío")

        if not payments:
            raise ValidationError("Cada venta debe tener al menos una línea de pago")

        validated_items: list[SaleItemSnapshot] = []
        for item in items:
            barcode = item.barcode.strip()
            name = item.name.strip()
            if not barcode or not name:
                raise ValidationError("Cada artículo de venta requiere barcode y name")
            qty = require_crc_int(item.qty, "item.qty")
            unit_price_crc = require_crc_int(
                item.unit_price_crc, "item.unit_price_crc", allow_zero=True
            )
            assert qty is not None and unit_price_crc is not None
            validated_items.append(
                SaleItemSnapshot(
                    barcode=barcode,
                    name=name,
                    qty=qty,
                    unit_price_crc=unit_price_crc,
                )
            )

        if customer_id is not None and self._customers.get_by_id(customer_id) is None:
            raise NotFoundError(f"Cliente {customer_id} no encontrado")

        payments_sum = 0
        credit_total_crc = 0
        validated_lines: list[tuple[str, int, str | None]] = []

        for line in payments:
            amount = require_crc_int(line.amount_crc, "payment.amount_crc")
            assert amount is not None
            method_code = line.payment_method_code.strip()
            if not method_code:
                raise ValidationError("payment_method_code no puede estar vacío")
            method = self._payment_methods.get_by_code(method_code)
            if method is None:
                raise ValidationError(
                    f"Método de pago desconocido: {method_code}"
                )
            if not method.enabled:
                raise ValidationError(
                    f"Método de pago deshabilitado en v1: {method.code}"
                )
            if method.requires_customer and customer_id is None:
                raise ValidationError(
                    f"El método de pago '{method.code}' requiere customer_id"
                )
            reference = (
                None
                if line.reference is None
                else (line.reference.strip() or None)
            )
            payments_sum += amount
            if method.code == "credit":
                credit_total_crc += amount
            validated_lines.append((method.code, amount, reference))

        if payments_sum != validated_total:
            raise ValidationError(
                f"La suma de pagos ({payments_sum} CRC) no coincide con total_crc ({validated_total} CRC)"
            )

        limit_status: CreditLimitStatus | None = None
        if credit_total_crc > 0:
            assert customer_id is not None
            limit_status = self._customers.evaluate_credit_limit(
                customer_id, credit_total_crc
            )
            if limit_status.is_exceeded and not confirm_credit_override:
                if self._event_bus is not None:
                    self._event_bus.publish(
                        CreditLimitExceeded(
                            customer_id=limit_status.customer_id,
                            balance_crc=limit_status.balance_crc,
                            credit_limit_crc=limit_status.credit_limit_crc,
                            charge_crc=limit_status.charge_crc,
                            exceeded_by_crc=limit_status.exceeded_by_crc,
                            sale_id=None,
                            confirmed=False,
                        )
                    )
                raise CreditLimitError(
                    customer_id=limit_status.customer_id,
                    balance_crc=limit_status.balance_crc,
                    credit_limit_crc=limit_status.credit_limit_crc,
                    charge_crc=limit_status.charge_crc,
                    exceeded_by_crc=limit_status.exceeded_by_crc,
                )

        timestamp = created_at or utc_now_iso()
        with self._conn:
            sale_cursor = self._conn.execute(
                """
                INSERT INTO sales (created_at, subtotal_crc, total_crc, customer_id, status)
                VALUES (?, ?, ?, ?, ?)
                """,
                (timestamp, validated_subtotal, validated_total, customer_id, clean_status),
            )
            sale_id = int(sale_cursor.lastrowid)

            for item in validated_items:
                self._conn.execute(
                    """
                    INSERT INTO sale_items (
                        sale_id, barcode, name, qty, unit_price_crc
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        sale_id,
                        item.barcode,
                        item.name,
                        item.qty,
                        item.unit_price_crc,
                    ),
                )

            for code, amount, reference in validated_lines:
                self._conn.execute(
                    """
                    INSERT INTO sale_payments (sale_id, payment_method_code, amount_crc, reference)
                    VALUES (?, ?, ?, ?)
                    """,
                    (sale_id, code, amount, reference),
                )

            if credit_total_crc > 0:
                assert customer_id is not None
                self._conn.execute(
                    """
                    INSERT INTO credit_ledger (
                        customer_id, sale_id, entry_type, payment_method_code, amount_crc, created_at
                    )
                    VALUES (?, ?, 'charge', 'credit', ?, ?)
                    """,
                    (customer_id, sale_id, credit_total_crc, timestamp),
                )
                self._conn.execute(
                    "UPDATE customers SET balance_crc = balance_crc + ? WHERE id = ?",
                    (credit_total_crc, customer_id),
                )

        result = self.get_by_id(sale_id)
        assert result is not None
        sale, saved_payments = result

        if self._event_bus is not None:
            if limit_status is not None and limit_status.is_exceeded:
                self._event_bus.publish(
                    CreditLimitExceeded(
                        customer_id=limit_status.customer_id,
                        balance_crc=limit_status.balance_crc,
                        credit_limit_crc=limit_status.credit_limit_crc,
                        charge_crc=limit_status.charge_crc,
                        exceeded_by_crc=limit_status.exceeded_by_crc,
                        sale_id=sale.id,
                        confirmed=True,
                    )
                )
            self._event_bus.publish(
                SaleCompleted(
                    sale_id=sale.id,
                    subtotal_crc=sale.subtotal_crc,
                    total_crc=sale.total_crc,
                    customer_id=sale.customer_id,
                    status=sale.status,
                    payments=saved_payments,
                    created_at=sale.created_at,
                )
            )

        return sale, saved_payments

    def get_by_id(self, sale_id: int) -> tuple[Sale, tuple[SalePayment, ...]] | None:
        sale_row = self._conn.execute(
            "SELECT * FROM sales WHERE id = ?", (sale_id,)
        ).fetchone()
        if sale_row is None:
            return None
        payment_rows = self._conn.execute(
            "SELECT * FROM sale_payments WHERE sale_id = ? ORDER BY id", (sale_id,)
        ).fetchall()
        return _row_to_sale(sale_row), tuple(
            _row_to_sale_payment(row) for row in payment_rows
        )

    def list_recent(
        self,
        *,
        limit: int = 50,
        created_from_utc: str | None = None,
        created_before_utc: str | None = None,
    ) -> list[tuple[Sale, tuple[SalePayment, ...]]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValidationError("limit debe ser un entero positivo")
        conditions: list[str] = []
        parameters: list[object] = []
        if created_from_utc is not None:
            conditions.append("created_at >= ?")
            parameters.append(created_from_utc)
        if created_before_utc is not None:
            conditions.append("created_at < ?")
            parameters.append(created_before_utc)
        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        sale_rows = self._conn.execute(
            f"SELECT * FROM sales {where_clause} ORDER BY id DESC LIMIT ?",
            (*parameters, limit),
        ).fetchall()
        results: list[tuple[Sale, tuple[SalePayment, ...]]] = []
        for sale_row in sale_rows:
            sale = _row_to_sale(sale_row)
            payment_rows = self._conn.execute(
                "SELECT * FROM sale_payments WHERE sale_id = ? ORDER BY id", (sale.id,)
            ).fetchall()
            results.append(
                (sale, tuple(_row_to_sale_payment(row) for row in payment_rows))
            )
        return results

    def list_for_report(
        self,
        *,
        created_from_utc: str | None = None,
        created_before_utc: str | None = None,
        include_items: bool = False,
    ) -> tuple[list[sqlite3.Row], list[sqlite3.Row], list[sqlite3.Row]]:
        conditions: list[str] = []
        parameters: list[object] = []
        if created_from_utc is not None:
            conditions.append("s.created_at >= ?")
            parameters.append(created_from_utc)
        if created_before_utc is not None:
            conditions.append("s.created_at < ?")
            parameters.append(created_before_utc)
        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        sale_rows = self._conn.execute(
            f"""
            SELECT s.id, s.created_at, s.total_crc, c.name AS customer_name
            FROM sales AS s
            LEFT JOIN customers AS c ON c.id = s.customer_id
            {where_clause}
            ORDER BY s.created_at DESC, s.id DESC
            """,
            parameters,
        ).fetchall()
        payment_rows = self._conn.execute(
            f"""
            SELECT p.sale_id, p.payment_method_code, p.amount_crc
            FROM sale_payments AS p
            JOIN sales AS s ON s.id = p.sale_id
            {where_clause}
            ORDER BY s.id DESC, p.id
            """,
            parameters,
        ).fetchall()
        item_rows: list[sqlite3.Row] = []
        if include_items:
            item_rows = self._conn.execute(
                f"""
                SELECT i.sale_id, i.barcode, i.name, i.qty, i.unit_price_crc
                FROM sale_items AS i
                JOIN sales AS s ON s.id = i.sale_id
                {where_clause}
                ORDER BY s.id DESC, i.id
                """,
                parameters,
            ).fetchall()
        return sale_rows, payment_rows, item_rows
