"""Unit tests for La PulTica Phase 1 (core models, SQLite WAL schema, repos, events)."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import tempfile
import unittest

from app.core import (
    SCHEMA_VERSION,
    CreditLedgerRepository,
    CreditLimitError,
    CreditLimitExceeded,
    CustomerRepository,
    EventBus,
    PaymentLineInput,
    PaymentMethodRepository,
    ProductRepository,
    SaleCompleted,
    SaleRepository,
    ValidationError,
    connect,
    get_journal_mode,
    get_schema_version,
    apply_migrations,
    init_db,
    seed_payment_methods,
)


EXPECTED_SCHEMA: dict[str, list[str]] = {
    "products": [
        "id",
        "barcode",
        "name",
        "price_crc",
        "cost_crc",
        "stock_qty",
        "is_favorite",
        "favorite_order",
        "image_url",
        "active",
        "updated_at",
    ],
    "payment_methods": [
        "code",
        "label",
        "requires_customer",
        "enabled",
    ],
    "sales": [
        "id",
        "created_at",
        "subtotal_crc",
        "total_crc",
        "customer_id",
        "status",
    ],
    "sale_payments": [
        "id",
        "sale_id",
        "payment_method_code",
        "amount_crc",
        "reference",
    ],
    "sale_items": [
        "id",
        "sale_id",
        "barcode",
        "name",
        "qty",
        "unit_price_crc",
    ],
    "customers": [
        "id",
        "name",
        "phone",
        "credit_limit_crc",
        "balance_crc",
        "notes",
        "is_active",
        "created_at",
    ],
    "credit_ledger": [
        "id",
        "customer_id",
        "sale_id",
        "entry_type",
        "payment_method_code",
        "amount_crc",
        "created_at",
    ],
}


class Phase1CoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "pos.db"
        init_db(self.db_path)
        self.conn = connect(self.db_path)
        self.bus = EventBus()

        self.payment_methods = PaymentMethodRepository(self.conn)
        self.products = ProductRepository(self.conn)
        self.customers = CustomerRepository(self.conn)
        self.ledger = CreditLedgerRepository(self.conn, event_bus=self.bus)
        self.sales = SaleRepository(self.conn, event_bus=self.bus)

    def tearDown(self) -> None:
        self.conn.close()
        self._tmp.cleanup()

    def test_wal_mode_tables_columns_and_schema_version(self) -> None:
        self.assertEqual(get_journal_mode(self.conn), "wal")
        self.assertEqual(get_schema_version(self.conn), SCHEMA_VERSION)

        rows = self.conn.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        ).fetchall()
        actual_tables = {row["name"] for row in rows}
        self.assertEqual(actual_tables, set(EXPECTED_SCHEMA.keys()))

        for table, expected_cols in EXPECTED_SCHEMA.items():
            col_rows = self.conn.execute(f"PRAGMA table_info({table})").fetchall()
            actual_cols = [row["name"] for row in col_rows]
            self.assertEqual(actual_cols, expected_cols, f"Column mismatch in {table}")

    def test_init_db_and_seed_are_idempotent(self) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE payment_methods SET enabled = 1 WHERE code = 'card'"
            )
        init_db(self.db_path)
        seed_payment_methods(self.conn)

        card = self.payment_methods.get_by_code("card")
        self.assertIsNotNone(card)
        assert card is not None
        self.assertFalse(card.enabled)
        self.assertEqual(len(self.payment_methods.list_all()), 4)

    def test_v1_database_migrates_customers_and_sale_item_snapshots(self) -> None:
        legacy_path = Path(self._tmp.name) / "legacy.db"
        legacy = sqlite3.connect(legacy_path)
        legacy.executescript(
            """
            CREATE TABLE products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                barcode TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                price_crc INTEGER NOT NULL CHECK (price_crc >= 0),
                cost_crc INTEGER,
                image_url TEXT,
                active INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                credit_limit_crc INTEGER NOT NULL,
                balance_crc INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                subtotal_crc INTEGER NOT NULL,
                total_crc INTEGER NOT NULL,
                customer_id INTEGER REFERENCES customers(id),
                status TEXT NOT NULL DEFAULT 'completed'
            );
            INSERT INTO customers (name, phone, credit_limit_crc, balance_crc)
            VALUES ('Cliente existente', '88881234', 5000, 1200);
            PRAGMA user_version = 1;
            """
        )
        legacy.close()

        conn = connect(legacy_path)
        try:
            self.assertEqual(apply_migrations(conn), SCHEMA_VERSION)
            self.assertEqual(apply_migrations(conn), SCHEMA_VERSION)
            customer = conn.execute(
                "SELECT * FROM customers WHERE id = 1"
            ).fetchone()
            self.assertEqual(customer["balance_crc"], 1200)
            self.assertEqual(customer["notes"], "")
            self.assertEqual(customer["is_active"], 1)
            self.assertTrue(customer["created_at"].endswith("+00:00"))
            self.assertEqual(
                [
                    row["name"]
                    for row in conn.execute("PRAGMA table_info(sale_items)")
                ],
                ["id", "sale_id", "barcode", "name", "qty", "unit_price_crc"],
            )
        finally:
            conn.close()

    def test_payment_methods_seed(self) -> None:
        methods = {m.code: m for m in self.payment_methods.list_all()}
        self.assertEqual(set(methods.keys()), {"cash", "sinpe", "credit", "card"})

        self.assertTrue(methods["cash"].enabled)
        self.assertFalse(methods["cash"].requires_customer)

        self.assertTrue(methods["sinpe"].enabled)
        self.assertFalse(methods["sinpe"].requires_customer)

        self.assertTrue(methods["credit"].enabled)
        self.assertTrue(methods["credit"].requires_customer)

        self.assertFalse(methods["card"].enabled)
        self.assertFalse(methods["card"].requires_customer)

        enabled_codes = [m.code for m in self.payment_methods.list_enabled()]
        self.assertEqual(enabled_codes, ["cash", "sinpe", "credit"])

    def test_products_default_cost_and_image_and_require_int_crc(self) -> None:
        product = self.products.create(
            barcode="7441001000011",
            name="Arroz Tío Pelón 1kg",
            price_crc=1350,
            image_url=None,
        )
        self.assertEqual(product.price_crc, 1350)
        self.assertEqual(product.cost_crc, 0)
        self.assertIsNone(product.image_url)

        found = self.products.get_by_barcode("7441001000011")
        self.assertEqual(found, product)

        with self.assertRaises(sqlite3.IntegrityError):
            self.products.create(
                barcode="7441001000011",
                name="Duplicado",
                price_crc=1000,
            )

        with self.assertRaises(ValidationError):
            self.products.create(barcode="123", name="Mal precio", price_crc=100.5)  # type: ignore[arg-type]

        with self.assertRaises(ValidationError):
            self.products.create(barcode="124", name="Bool precio", price_crc=True)  # type: ignore[arg-type]

        with self.assertRaises(sqlite3.IntegrityError):
            with self.conn:
                self.conn.execute(
                    """
                    INSERT INTO products (barcode, name, price_crc, active, updated_at)
                    VALUES ('999', 'Decimal DB', 99.5, 1, '2026-01-01T00:00:00+00:00')
                    """
                )

    def test_credit_ledger_charge_and_payment_rules(self) -> None:
        customer = self.customers.create(
            name="María Rodríguez",
            phone="8888-1111",
            credit_limit_crc=10000,
            balance_crc=0,
        )

        # Charge with payment_method_code=None is permitted by contract.
        charge = self.ledger.record_charge(
            customer_id=customer.id,
            amount_crc=4000,
            payment_method_code=None,
        )
        self.assertEqual(charge.entry_type, "charge")
        self.assertIsNone(charge.payment_method_code)
        updated = self.customers.get_by_id(customer.id)
        assert updated is not None
        self.assertEqual(updated.balance_crc, 4000)

        # Payment with cash and sinpe succeed and reduce balance_crc.
        pay_cash = self.ledger.record_payment(
            customer_id=customer.id,
            amount_crc=1500,
            payment_method_code="cash",
        )
        self.assertEqual(pay_cash.entry_type, "payment")
        self.assertEqual(pay_cash.payment_method_code, "cash")

        pay_sinpe = self.ledger.record_payment(
            customer_id=customer.id,
            amount_crc=1000,
            payment_method_code="sinpe",
        )
        self.assertEqual(pay_sinpe.payment_method_code, "sinpe")

        updated = self.customers.get_by_id(customer.id)
        assert updated is not None
        self.assertEqual(updated.balance_crc, 1500)

        # Invalid payment methods for payments must be rejected in repo...
        for bad_method in ("credit", "card", "other"):
            with self.assertRaises(ValidationError):
                self.ledger.record_payment(
                    customer_id=customer.id,
                    amount_crc=500,
                    payment_method_code=bad_method,
                )

        # ...and directly at SQLite CHECK constraint level (including NULL).
        for raw_method in (None, "credit", "card"):
            with self.assertRaises(sqlite3.IntegrityError):
                with self.conn:
                    self.conn.execute(
                        """
                        INSERT INTO credit_ledger (
                            customer_id, sale_id, entry_type, payment_method_code, amount_crc, created_at
                        )
                        VALUES (?, NULL, 'payment', ?, 500, '2026-01-01T00:00:00+00:00')
                        """,
                        (customer.id, raw_method),
                    )

        # Invalid entry_type rejected at DB level.
        with self.assertRaises(sqlite3.IntegrityError):
            with self.conn:
                self.conn.execute(
                    """
                    INSERT INTO credit_ledger (
                        customer_id, sale_id, entry_type, payment_method_code, amount_crc, created_at
                    )
                    VALUES (?, NULL, 'adjustment', 'cash', 500, '2026-01-01T00:00:00+00:00')
                    """,
                    (customer.id,),
                )

        # Overpayment rejected.
        with self.assertRaises(ValidationError):
            self.ledger.record_payment(
                customer_id=customer.id,
                amount_crc=2000,
                payment_method_code="cash",
            )

    def test_event_bus_subscribe_unsubscribe_and_clear(self) -> None:
        received: list[SaleCompleted] = []

        def listener(event: SaleCompleted) -> None:
            received.append(event)

        self.bus.subscribe(SaleCompleted, listener)
        event = SaleCompleted(
            sale_id=1,
            subtotal_crc=1000,
            total_crc=1000,
            customer_id=None,
            status="completed",
            payments=(),
            created_at="2026-01-01T00:00:00+00:00",
        )
        self.bus.publish(event)
        self.assertEqual(received, [event])

        self.bus.unsubscribe(SaleCompleted, listener)
        self.bus.publish(event)
        self.assertEqual(len(received), 1)

        self.bus.subscribe(SaleCompleted, listener)
        self.bus.clear()
        self.bus.publish(event)
        self.assertEqual(len(received), 1)

    def test_sale_completed_event_and_payment_validations(self) -> None:
        completed_events: list[SaleCompleted] = []
        self.bus.subscribe(SaleCompleted, completed_events.append)

        # Card is disabled in v1.
        with self.assertRaises(ValidationError):
            self.sales.create_sale(
                subtotal_crc=2000,
                total_crc=2000,
                payments=[PaymentLineInput("card", 2000)],
            )

        # Credit requires customer_id.
        with self.assertRaises(ValidationError):
            self.sales.create_sale(
                subtotal_crc=2000,
                total_crc=2000,
                payments=[PaymentLineInput("credit", 2000)],
            )

        # Split payment in cash + sinpe succeeds and emits SaleCompleted.
        sale, payments = self.sales.create_sale(
            subtotal_crc=3500,
            total_crc=3500,
            payments=[
                PaymentLineInput("cash", 2000),
                PaymentLineInput("sinpe", 1500, reference="SINPE-001"),
            ],
        )
        self.assertEqual(sale.total_crc, 3500)
        self.assertEqual(len(payments), 2)
        self.assertEqual(len(completed_events), 1)
        self.assertEqual(completed_events[0].sale_id, sale.id)
        self.assertEqual(completed_events[0].total_crc, 3500)
        self.assertEqual(len(completed_events[0].payments), 2)

    def test_credit_limit_exceeded_event_and_override_flow(self) -> None:
        limit_events: list[CreditLimitExceeded] = []
        completed_events: list[SaleCompleted] = []
        self.bus.subscribe(CreditLimitExceeded, limit_events.append)
        self.bus.subscribe(SaleCompleted, completed_events.append)

        customer = self.customers.create(
            name="Carlos Méndez",
            phone="8888-2222",
            credit_limit_crc=5000,
            balance_crc=3500,
        )

        # Attempt without confirmation: rejected, emits CreditLimitExceeded(confirmed=False), no SaleCompleted.
        with self.assertRaises(CreditLimitError) as ctx:
            self.sales.create_sale(
                subtotal_crc=2500,
                total_crc=2500,
                customer_id=customer.id,
                payments=[PaymentLineInput("credit", 2500)],
            )
        self.assertEqual(ctx.exception.exceeded_by_crc, 1000)
        self.assertEqual(len(limit_events), 1)
        self.assertFalse(limit_events[0].confirmed)
        self.assertEqual(limit_events[0].exceeded_by_crc, 1000)
        self.assertIsNone(limit_events[0].sale_id)
        self.assertEqual(completed_events, [])

        still_same = self.customers.get_by_id(customer.id)
        assert still_same is not None
        self.assertEqual(still_same.balance_crc, 3500)

        # Retry with explicit confirmation: succeeds, updates balance_crc and ledger, emits both events.
        sale, _ = self.sales.create_sale(
            subtotal_crc=2500,
            total_crc=2500,
            customer_id=customer.id,
            payments=[PaymentLineInput("credit", 2500)],
            confirm_credit_override=True,
        )
        self.assertEqual(len(limit_events), 2)
        self.assertTrue(limit_events[1].confirmed)
        self.assertEqual(limit_events[1].sale_id, sale.id)
        self.assertEqual(limit_events[1].exceeded_by_crc, 1000)
        self.assertEqual(len(completed_events), 1)
        self.assertEqual(completed_events[0].sale_id, sale.id)

        after = self.customers.get_by_id(customer.id)
        assert after is not None
        self.assertEqual(after.balance_crc, 6000)

        entries = self.ledger.list_by_customer(customer.id)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].entry_type, "charge")
        self.assertEqual(entries[0].sale_id, sale.id)
        self.assertEqual(entries[0].payment_method_code, "credit")
        self.assertEqual(entries[0].amount_crc, 2500)


if __name__ == "__main__":
    unittest.main()
