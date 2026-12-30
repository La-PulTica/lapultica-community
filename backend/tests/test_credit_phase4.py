"""Unit and integration tests for La PulTica Phase 4 (customers CRUD, fiados, payments, alerts)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest

from app.core import (
    CreditLedgerRepository,
    CreditLimitError,
    CreditLimitExceeded,
    CustomerRepository,
    EventBus,
    NotFoundError,
    PaymentLineInput,
    ProductRepository,
    SaleCompleted,
    SaleItemInput,
    SaleService,
    ValidationError,
    connect,
    init_db,
)

_HAS_FASTAPI = (
    importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("httpx") is not None
    and importlib.util.find_spec("multipart") is not None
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


class Phase4CoreCreditTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "pos.db"
        init_db(self.db_path)
        self.conn = connect(self.db_path)
        self.bus = EventBus()

        self.products = ProductRepository(self.conn)
        self.customers = CustomerRepository(self.conn)
        self.ledger = CreditLedgerRepository(self.conn, event_bus=self.bus)
        self.sales_service = SaleService(self.conn, event_bus=self.bus)

        self.rice = self.products.create(
            barcode="7441001000011",
            name="Arroz 1kg",
            price_crc=1500,
        )

    def tearDown(self) -> None:
        self.conn.close()
        self._tmp.cleanup()

    def test_no_extra_tables_or_columns_added(self) -> None:
        rows = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        self.assertEqual({row["name"] for row in rows}, set(EXPECTED_SCHEMA.keys()))

        for table, expected_cols in EXPECTED_SCHEMA.items():
            col_rows = self.conn.execute(f"PRAGMA table_info({table})").fetchall()
            self.assertEqual([row["name"] for row in col_rows], expected_cols)

    def test_customer_crud_and_search(self) -> None:
        # Create
        alice = self.customers.create(
            name="Alicia Mora",
            phone="8888-0001",
            credit_limit_crc=10000,
            balance_crc=0,
        )
        bob = self.customers.create(
            name="Roberto 100%",
            phone="7777-0002",
            credit_limit_crc=5000,
            balance_crc=1000,
        )

        # Read & list
        self.assertEqual(self.customers.get_by_id(alice.id), alice)
        self.assertIsNone(self.customers.get_by_id(99999))
        self.assertEqual(
            [c.id for c in self.customers.list_all()], [alice.id, bob.id]
        )

        # Search by name, phone, and escaped wildcard
        self.assertEqual(
            [c.id for c in self.customers.search("alicia")], [alice.id]
        )
        self.assertEqual(
            [c.id for c in self.customers.search("7777")], [bob.id]
        )
        self.assertEqual(
            [c.id for c in self.customers.search("100%")], [bob.id]
        )
        self.assertEqual(
            [c.id for c in self.customers.search("   ")], [alice.id, bob.id]
        )

        # Update partial & full (keeps balance_crc untouched)
        updated_bob = self.customers.update(
            bob.id,
            phone="7777-9999",
            credit_limit_crc=8000,
        )
        self.assertEqual(updated_bob.name, "Roberto 100%")
        self.assertEqual(updated_bob.phone, "7777-9999")
        self.assertEqual(updated_bob.credit_limit_crc, 8000)
        self.assertEqual(updated_bob.balance_crc, 1000)

        # Update validation & not found
        with self.assertRaises(NotFoundError):
            self.customers.update(99999, name="No Existe")
        with self.assertRaises(ValidationError):
            self.customers.update(alice.id, name="   ")
        self.assertEqual(self.customers.update(alice.id, phone="   ").phone, "")
        with self.assertRaises(ValidationError):
            self.customers.update(alice.id, credit_limit_crc=100.5)  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            self.customers.update(alice.id, credit_limit_crc=-1)

        # Delete customer without history succeeds
        self.customers.delete(alice.id)
        self.assertIsNone(self.customers.get_by_id(alice.id))
        with self.assertRaises(NotFoundError):
            self.customers.delete(alice.id)

        # Delete customer with credit_ledger history raises IntegrityError
        self.ledger.record_charge(
            customer_id=bob.id, amount_crc=500, payment_method_code=None
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.customers.delete(bob.id)

    def test_confirm_credit_override_requires_exact_boolean(self) -> None:
        for invalid_value in (1, 0, "true", None, []):
            with self.subTest(confirm_credit_override=invalid_value):
                with self.assertRaises(ValidationError):
                    self.sales_service.create_sale(
                        items=[
                            SaleItemInput(
                                barcode=self.rice.barcode,
                                quantity=1,
                            )
                        ],
                        payments=[PaymentLineInput("cash", 1500)],
                        confirm_credit_override=invalid_value,  # type: ignore[arg-type]
                    )

    def test_sale_service_credit_limit_exact_boundary_and_override(self) -> None:
        limit_events: list[CreditLimitExceeded] = []
        completed_events: list[SaleCompleted] = []
        self.bus.subscribe(CreditLimitExceeded, limit_events.append)
        self.bus.subscribe(SaleCompleted, completed_events.append)

        customer = self.customers.create(
            name="Marta Vargas",
            phone="8888-4444",
            credit_limit_crc=3000,
            balance_crc=0,
        )

        # Exact boundary (0 + 3000 == 3000) succeeds without CreditLimitExceeded.
        sale1, _, _ = self.sales_service.create_sale(
            items=[SaleItemInput(barcode=self.rice.barcode, quantity=2)],
            customer_id=customer.id,
            payments=[PaymentLineInput("credit", 3000)],
        )
        self.assertEqual(sale1.total_crc, 3000)
        self.assertEqual(limit_events, [])
        self.assertEqual(len(completed_events), 1)
        self.assertEqual(self.customers.get_by_id(customer.id).balance_crc, 3000)  # type: ignore[union-attr]

        # Next credit sale exceeds limit by 1500 CRC -> blocked without confirmation.
        with self.assertRaises(CreditLimitError) as ctx:
            self.sales_service.create_sale(
                items=[SaleItemInput(barcode=self.rice.barcode, quantity=1)],
                customer_id=customer.id,
                payments=[PaymentLineInput("credit", 1500)],
            )
        self.assertEqual(ctx.exception.exceeded_by_crc, 1500)
        self.assertEqual(len(limit_events), 1)
        self.assertFalse(limit_events[0].confirmed)
        self.assertEqual(limit_events[0].exceeded_by_crc, 1500)
        self.assertIsNone(limit_events[0].sale_id)
        self.assertEqual(len(completed_events), 1)
        self.assertEqual(self.customers.get_by_id(customer.id).balance_crc, 3000)  # type: ignore[union-attr]

        # Retry with explicit confirmation succeeds, updates balance and ledger.
        sale2, _, receipt2 = self.sales_service.create_sale(
            items=[SaleItemInput(barcode=self.rice.barcode, quantity=1)],
            customer_id=customer.id,
            payments=[PaymentLineInput("credit", 1500)],
            confirm_credit_override=True,
        )
        self.assertEqual(receipt2.total_crc, 1500)
        self.assertEqual(len(limit_events), 2)
        self.assertTrue(limit_events[1].confirmed)
        self.assertEqual(limit_events[1].sale_id, sale2.id)
        self.assertEqual(limit_events[1].exceeded_by_crc, 1500)
        self.assertEqual(len(completed_events), 2)
        self.assertEqual(self.customers.get_by_id(customer.id).balance_crc, 4500)  # type: ignore[union-attr]

        # Split cash + credit only charges the credit portion to credit_ledger.
        sale3, _, _ = self.sales_service.create_sale(
            subtotal_crc=2000,
            total_crc=2000,
            customer_id=customer.id,
            payments=[
                PaymentLineInput("cash", 1200),
                PaymentLineInput("credit", 800),
            ],
            confirm_credit_override=True,
        )
        self.assertEqual(self.customers.get_by_id(customer.id).balance_crc, 5300)  # type: ignore[union-attr]
        entries = self.ledger.list_by_customer(customer.id)
        self.assertEqual(len(entries), 3)
        self.assertEqual([e.entry_type for e in entries], ["charge", "charge", "charge"])
        self.assertEqual([e.amount_crc for e in entries], [3000, 1500, 800])
        self.assertEqual([e.sale_id for e in entries], [sale1.id, sale2.id, sale3.id])

        # Record abono in cash and sinpe.
        self.ledger.record_payment(
            customer_id=customer.id, amount_crc=2000, payment_method_code="cash"
        )
        self.ledger.record_payment(
            customer_id=customer.id, amount_crc=1300, payment_method_code="sinpe"
        )
        self.assertEqual(self.customers.get_by_id(customer.id).balance_crc, 2000)  # type: ignore[union-attr]

        # Reject invalid payment methods and overpayment.
        for bad_method in ("credit", "card", "other"):
            with self.assertRaises(ValidationError):
                self.ledger.record_payment(
                    customer_id=customer.id,
                    amount_crc=500,
                    payment_method_code=bad_method,
                )
        with self.assertRaises(ValidationError):
            self.ledger.record_payment(
                customer_id=customer.id,
                amount_crc=2500,
                payment_method_code="cash",
            )


@unittest.skipUnless(
    _HAS_FASTAPI, "Requiere fastapi, httpx y python-multipart instalados"
)
class Phase4ApiIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        from fastapi.testclient import TestClient

        from app.api.app import create_app
        from app.api.storage import MediaStorage

        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "pos.db"
        self.storage = MediaStorage(media_dir=Path(self._tmp.name) / "media")
        self.app = create_app(
            db_path=self.db_path,
            media_storage=self.storage,
            enabled_plugins=["excel_importer"],
        )
        self.client = TestClient(self.app)
        self.limit_events: list[CreditLimitExceeded] = []
        self.completed_events: list[SaleCompleted] = []
        self.app.state.event_bus.subscribe(
            CreditLimitExceeded, self.limit_events.append
        )
        self.app.state.event_bus.subscribe(
            SaleCompleted, self.completed_events.append
        )

    def tearDown(self) -> None:
        self.app.state.plugin_conn.close()
        self._tmp.cleanup()

    def test_customers_crud_api_validations(self) -> None:
        # Create
        created = self.client.post(
            "/api/customers",
            json={
                "name": "Luis Chaves",
                "phone": "8888-5555",
                "credit_limit_crc": 15000,
            },
        )
        self.assertEqual(created.status_code, 201)
        customer_id = created.json()["id"]
        self.assertEqual(created.json()["balance_crc"], 0)
        self.assertEqual(created.json()["credit_limit_crc"], 15000)
        self.assertEqual(created.json()["notes"], "")
        self.assertTrue(created.json()["is_active"])
        self.assertTrue(created.json()["created_at"])

        arbitrary_balance = self.client.post(
            "/api/customers",
            json={
                "name": "Saldo arbitrario",
                "phone": "8888-5557",
                "balance_crc": 999999,
            },
        )
        self.assertEqual(arbitrary_balance.status_code, 422)
        self.assertNotIn(
            "8888-5557",
            [
                customer["phone"]
                for customer in self.client.get("/api/customers").json()
            ],
        )

        default_limit = self.client.post(
            "/api/customers",
            json={"name": "Default Limit", "phone": "8888-5556"},
        )
        self.assertEqual(default_limit.status_code, 201)
        self.assertEqual(default_limit.json()["credit_limit_crc"], 0)

        no_phone = self.client.post(
            "/api/customers",
            json={"name": "Sin teléfono"},
        )
        self.assertEqual(no_phone.status_code, 201)
        self.assertEqual(no_phone.json()["phone"], "")

        # Strict integer CRC validation (float/bool rejected)
        for bad_limit in (1500.5, 1500.0, True, "1500", -10):
            resp = self.client.post(
                "/api/customers",
                json={
                    "name": "Malo",
                    "phone": "8888-0000",
                    "credit_limit_crc": bad_limit,
                },
            )
            self.assertEqual(resp.status_code, 422)

        # List & search
        listing = self.client.get("/api/customers")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.json()), 3)

        search = self.client.get("/api/customers", params={"q": "chaves"})
        self.assertEqual(search.status_code, 200)
        self.assertEqual([c["id"] for c in search.json()], [customer_id])

        # Get detail & 404
        detail = self.client.get(f"/api/customers/{customer_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["name"], "Luis Chaves")
        self.assertEqual(self.client.get("/api/customers/99999").status_code, 404)

        # Update (cannot mutate balance_crc directly via PUT)
        bad_update = self.client.put(
            f"/api/customers/{customer_id}",
            json={"balance_crc": 0},
        )
        self.assertEqual(bad_update.status_code, 422)

        updated = self.client.put(
            f"/api/customers/{customer_id}",
            json={
                "phone": "8999-1234",
                "credit_limit_crc": 20000,
                "notes": "Cliente frecuente",
                "is_active": False,
            },
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["phone"], "8999-1234")
        self.assertEqual(updated.json()["credit_limit_crc"], 20000)
        self.assertEqual(updated.json()["notes"], "Cliente frecuente")
        self.assertFalse(updated.json()["is_active"])

        duplicate = self.client.post(
            "/api/customers",
            json={"name": "Duplicado", "phone": "+506 8999-1234"},
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertIn("ya está registrado", duplicate.json()["detail"]["message"])
        self.assertEqual(
            duplicate.json()["detail"]["customer_id"], customer_id
        )
        duplicate_update = self.client.put(
            f"/api/customers/{default_limit.json()['id']}",
            json={"phone": "8999 1234"},
        )
        self.assertEqual(duplicate_update.status_code, 409)

        for invalid_limit in (2.5, True, "20"):
            invalid_update = self.client.put(
                f"/api/customers/{customer_id}",
                json={"credit_limit_crc": invalid_limit},
            )
            self.assertEqual(invalid_update.status_code, 422)
        self.assertEqual(self.client.put("/api/customers/99999", json={"name": "X"}).status_code, 404)

        # Delete customer with no history succeeds
        deleted = self.client.delete(f"/api/customers/{customer_id}")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(self.client.get(f"/api/customers/{customer_id}").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/customers/{customer_id}").status_code, 404)

    def test_credit_sale_limit_alert_override_and_abonos_flow(self) -> None:
        customer = self.client.post(
            "/api/customers",
            json={
                "name": "Elena Rojas",
                "phone": "8777-2222",
                "credit_limit_crc": 5000,
            },
        ).json()
        cid = customer["id"]

        # 1) Credit sale within limit -> 201, charge recorded, balance updated.
        sale1 = self.client.post(
            "/api/sales",
            json={
                "subtotal_crc": 3000,
                "total_crc": 3000,
                "customer_id": cid,
                "payments": [{"payment_method_code": "credit", "amount_crc": 3000}],
            },
        )
        self.assertEqual(sale1.status_code, 201)
        self.assertEqual(self.client.get(f"/api/customers/{cid}").json()["balance_crc"], 3000)
        self.assertEqual(self.limit_events, [])

        # 2) Credit sale exceeding limit without confirmation -> 409 with exceeded_by_crc.
        over = self.client.post(
            "/api/sales",
            json={
                "subtotal_crc": 3500,
                "total_crc": 3500,
                "customer_id": cid,
                "payments": [{"payment_method_code": "credit", "amount_crc": 3500}],
            },
        )
        self.assertEqual(over.status_code, 409)
        detail = over.json()["detail"]
        self.assertEqual(detail["customer_id"], cid)
        self.assertEqual(detail["balance_crc"], 3000)
        self.assertEqual(detail["credit_limit_crc"], 5000)
        self.assertEqual(detail["charge_crc"], 3500)
        self.assertEqual(detail["exceeded_by_crc"], 1500)
        self.assertTrue(detail["requires_confirmation"])
        self.assertEqual(len(self.limit_events), 1)
        self.assertFalse(self.limit_events[0].confirmed)
        self.assertEqual(self.client.get(f"/api/customers/{cid}").json()["balance_crc"], 3000)
        self.assertEqual(len(self.completed_events), 1)

        # 3) Retry with explicit confirmation -> 201, updates balance, emits both events.
        confirmed = self.client.post(
            "/api/sales",
            json={
                "subtotal_crc": 3500,
                "total_crc": 3500,
                "customer_id": cid,
                "confirm_credit_override": True,
                "payments": [{"payment_method_code": "credit", "amount_crc": 3500}],
            },
        )
        self.assertEqual(confirmed.status_code, 201)
        sale2_id = confirmed.json()["id"]
        self.assertEqual(len(self.limit_events), 2)
        self.assertTrue(self.limit_events[1].confirmed)
        self.assertEqual(self.limit_events[1].sale_id, sale2_id)
        self.assertEqual(len(self.completed_events), 2)
        self.assertEqual(self.client.get(f"/api/customers/{cid}").json()["balance_crc"], 6500)

        # 4) Delete customer with sales/ledger -> 409 Conflict.
        self.assertEqual(self.client.delete(f"/api/customers/{cid}").status_code, 409)

        # 5) Record abonos with cash and sinpe.
        pay_cash = self.client.post(
            f"/api/customers/{cid}/payments",
            json={"payment_method_code": "cash", "amount_crc": 2500},
        )
        self.assertEqual(pay_cash.status_code, 201)
        self.assertEqual(pay_cash.json()["entry"]["entry_type"], "payment")
        self.assertEqual(pay_cash.json()["entry"]["payment_method_code"], "cash")
        self.assertEqual(pay_cash.json()["customer"]["balance_crc"], 4000)

        pay_sinpe = self.client.post(
            f"/api/customers/{cid}/payments",
            json={"payment_method_code": "sinpe", "amount_crc": 1000},
        )
        self.assertEqual(pay_sinpe.status_code, 201)
        self.assertEqual(pay_sinpe.json()["entry"]["payment_method_code"], "sinpe")
        self.assertEqual(pay_sinpe.json()["customer"]["balance_crc"], 3000)

        # 6) Reject invalid payment methods, overpayment, non-integer CRC, missing customer.
        for bad_method in ("credit", "card", "transfer"):
            resp = self.client.post(
                f"/api/customers/{cid}/payments",
                json={"payment_method_code": bad_method, "amount_crc": 500},
            )
            self.assertEqual(resp.status_code, 400)

        overpay = self.client.post(
            f"/api/customers/{cid}/payments",
            json={"payment_method_code": "cash", "amount_crc": 9999},
        )
        self.assertEqual(overpay.status_code, 400)

        float_pay = self.client.post(
            f"/api/customers/{cid}/payments",
            json={"payment_method_code": "cash", "amount_crc": 500.5},
        )
        self.assertEqual(float_pay.status_code, 422)

        missing_pay = self.client.post(
            "/api/customers/99999/payments",
            json={"payment_method_code": "cash", "amount_crc": 500},
        )
        self.assertEqual(missing_pay.status_code, 404)

        # 7) Ledger history lists charges and payments in order.
        ledger_resp = self.client.get(f"/api/customers/{cid}/ledger")
        self.assertEqual(ledger_resp.status_code, 200)
        entries = ledger_resp.json()
        self.assertEqual(
            [e["entry_type"] for e in entries],
            ["charge", "charge", "payment", "payment"],
        )
        self.assertEqual(
            [e["amount_crc"] for e in entries],
            [3000, 3500, 2500, 1000],
        )
        self.assertEqual(self.client.get("/api/customers/99999/ledger").status_code, 404)


if __name__ == "__main__":
    unittest.main()
