"""Unit and integration tests for La PulTica Phase 3 (sales, payments, products API, receipts)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest

from app.core import (
    CustomerRepository,
    EventBus,
    NotFoundError,
    PaymentLineInput,
    ProductRepository,
    SaleCompleted,
    SaleItemInput,
    SaleRepository,
    SaleService,
    ValidationError,
    connect,
    format_crc,
    init_db,
)

_HAS_FASTAPI = (
    importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("httpx") is not None
    and importlib.util.find_spec("multipart") is not None
)

EXPECTED_TABLES = {
    "products",
    "payment_methods",
    "sales",
    "sale_payments",
    "sale_items",
    "customers",
    "credit_ledger",
}

MINIMAL_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake-png-bytes"


class Phase3CoreSalesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "pos.db"
        init_db(self.db_path)
        self.conn = connect(self.db_path)
        self.bus = EventBus()
        self.products = ProductRepository(self.conn)
        self.customers = CustomerRepository(self.conn)
        self.sales_repo = SaleRepository(self.conn, event_bus=self.bus)
        self.sales_service = SaleService(self.conn, event_bus=self.bus)

        self.rice = self.products.create(
            barcode="7441001000011",
            name="Arroz 1kg",
            price_crc=1350,
            cost_crc=900,
        )
        self.beans = self.products.create(
            barcode="7441001000028",
            name="Frijoles Negros 1kg",
            price_crc=1100,
            cost_crc=750,
        )
        self.inactive = self.products.create(
            barcode="7441001000099",
            name="Producto Inactivo 100%",
            price_crc=500,
            active=False,
        )

    def tearDown(self) -> None:
        self.conn.close()
        self._tmp.cleanup()

    def test_no_extra_tables_or_columns_added(self) -> None:
        rows = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        self.assertEqual({row["name"] for row in rows}, EXPECTED_TABLES)

    def test_product_search_exact_barcode_partial_and_wildcards(self) -> None:
        by_barcode = self.products.search("7441001000028")
        self.assertEqual([p.id for p in by_barcode], [self.beans.id])

        by_name = self.products.search("arroz")
        self.assertEqual([p.id for p in by_name], [self.rice.id])

        # Active only excludes inactive by default.
        self.assertEqual(self.products.search("100%", active_only=True), [])
        # Escaped '%' matches literal '%', not every product.
        literal_match = self.products.search("100%", active_only=False)
        self.assertEqual([p.id for p in literal_match], [self.inactive.id])

    def test_sale_service_with_items_split_payments_and_receipt(self) -> None:
        events: list[SaleCompleted] = []
        self.bus.subscribe(SaleCompleted, events.append)

        # 2 * 1350 + 1 * 1100 = 3800 CRC
        sale, payments, receipt = self.sales_service.create_sale(
            items=[
                SaleItemInput(barcode="7441001000011", quantity=2),
                SaleItemInput(product_id=self.beans.id, quantity=1),
            ],
            payments=[
                PaymentLineInput(payment_method_code="cash", amount_crc=2000),
                PaymentLineInput(
                    payment_method_code="sinpe",
                    amount_crc=1800,
                    reference="  REF-987  ",
                ),
            ],
        )

        self.assertEqual(sale.subtotal_crc, 3800)
        self.assertEqual(sale.total_crc, 3800)
        self.assertIsNone(sale.customer_id)
        self.assertEqual(sale.status, "completed")
        self.assertEqual(len(payments), 2)
        self.assertEqual(payments[1].reference, "REF-987")

        # Event emitted once with persisted data.
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].sale_id, sale.id)
        self.assertEqual(events[0].total_crc, 3800)
        self.assertEqual(events[0].payments, payments)

        # Transient receipt includes items, enriched payment labels, and text summary.
        receipt_dict = receipt.to_dict()
        self.assertEqual(receipt_dict["currency"], "CRC")
        self.assertEqual(receipt_dict["store_name"], "La PulTica")
        self.assertEqual(len(receipt_dict["items"]), 2)
        self.assertEqual(receipt_dict["items"][0]["line_total_crc"], 2700)
        self.assertEqual(receipt_dict["payments"][0]["label"], "Efectivo")
        self.assertEqual(receipt_dict["payments"][1]["label"], "SINPE Móvil")
        self.assertIn("La PulTica", receipt_dict["summary_text"])
        self.assertIn(f"Tiquete #{sale.id}", receipt_dict["summary_text"])
        self.assertIn(format_crc(3800), receipt_dict["summary_text"])
        self.assertIn("REF-987", receipt_dict["summary_text"])

        # Re-loading the legacy receipt response still omits its transient item objects.
        reloaded = self.sales_service.get_receipt(sale.id)
        assert reloaded is not None
        self.assertEqual(reloaded.total_crc, 3800)
        self.assertEqual(reloaded.items, ())
        self.assertEqual(len(reloaded.payments), 2)

    def test_sale_validations_reject_invalid_methods_crc_and_credit_without_customer(self) -> None:
        events: list[SaleCompleted] = []
        self.bus.subscribe(SaleCompleted, events.append)

        # Disabled payment method (card).
        with self.assertRaises(ValidationError):
            self.sales_service.create_sale(
                subtotal_crc=1000,
                total_crc=1000,
                payments=[PaymentLineInput("card", 1000)],
            )

        # Unknown payment method.
        with self.assertRaises(ValidationError):
            self.sales_service.create_sale(
                subtotal_crc=1000,
                total_crc=1000,
                payments=[PaymentLineInput("crypto", 1000)],
            )

        # Credit without customer_id.
        with self.assertRaises(ValidationError):
            self.sales_service.create_sale(
                subtotal_crc=1000,
                total_crc=1000,
                payments=[PaymentLineInput("credit", 1000)],
            )

        # Non-integer CRC amounts.
        for bad_amount in (1000.5, True, "1000", 0, -500):
            with self.assertRaises(ValidationError):
                self.sales_service.create_sale(
                    subtotal_crc=1000,
                    total_crc=1000,
                    payments=[PaymentLineInput("cash", bad_amount)],  # type: ignore[arg-type]
                )

        # Zero total_crc rejected.
        with self.assertRaises(ValidationError):
            self.sales_service.create_sale(
                subtotal_crc=0,
                total_crc=0,
                payments=[PaymentLineInput("cash", 500)],
            )

        # Blank status rejected.
        with self.assertRaises(ValidationError):
            self.sales_service.create_sale(
                subtotal_crc=1000,
                total_crc=1000,
                payments=[PaymentLineInput("cash", 1000)],
                status="   ",
            )

        # Mismatched payment sum.
        with self.assertRaises(ValidationError):
            self.sales_service.create_sale(
                subtotal_crc=1500,
                total_crc=1500,
                payments=[PaymentLineInput("cash", 1000)],
            )

        # Mismatched explicit total vs items sum.
        with self.assertRaises(ValidationError):
            self.sales_service.create_sale(
                items=[SaleItemInput(barcode=self.rice.barcode, quantity=1)],
                total_crc=1000,
                payments=[PaymentLineInput("cash", 1000)],
            )

        # Inactive product rejected.
        with self.assertRaises(ValidationError):
            self.sales_service.create_sale(
                items=[SaleItemInput(barcode=self.inactive.barcode, quantity=1)],
                payments=[PaymentLineInput("cash", 500)],
            )

        # Missing product by barcode.
        with self.assertRaises(NotFoundError):
            self.sales_service.create_sale(
                items=[SaleItemInput(barcode="0000000000000", quantity=1)],
                payments=[PaymentLineInput("cash", 500)],
            )

        # Both product_id and barcode provided.
        with self.assertRaises(ValidationError):
            self.sales_service.create_sale(
                items=[
                    SaleItemInput(
                        product_id=self.rice.id,
                        barcode=self.rice.barcode,
                        quantity=1,
                    )
                ],
                payments=[PaymentLineInput("cash", 1350)],
            )

        # Nothing persisted and no SaleCompleted emitted.
        self.assertEqual(self.sales_repo.list_recent(), [])
        self.assertEqual(events, [])

    def test_transaction_rolls_back_on_sale_payment_insert_error(self) -> None:
        events: list[SaleCompleted] = []
        self.bus.subscribe(SaleCompleted, events.append)

        # Force SQLite failure on sale_payments insert after sales insert succeeds.
        with self.conn:
            self.conn.execute(
                """
                CREATE TRIGGER fail_sale_payments
                BEFORE INSERT ON sale_payments
                BEGIN
                    SELECT RAISE(ABORT, 'simulated payment write failure');
                END
                """
            )

        with self.assertRaises(sqlite3.IntegrityError):
            self.sales_service.create_sale(
                subtotal_crc=1350,
                total_crc=1350,
                payments=[PaymentLineInput("cash", 1350)],
            )

        # Both sales and sale_payments must remain empty, and no event emitted.
        sales_count = self.conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        payments_count = self.conn.execute(
            "SELECT COUNT(*) FROM sale_payments"
        ).fetchone()[0]
        self.assertEqual(sales_count, 0)
        self.assertEqual(payments_count, 0)
        self.assertEqual(events, [])


@unittest.skipUnless(
    _HAS_FASTAPI, "Requiere fastapi, httpx y python-multipart instalados"
)
class Phase3ApiIntegrationTests(unittest.TestCase):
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
        self.conn = connect(self.db_path)
        self.customers = CustomerRepository(self.conn)
        self.emitted_sales: list[SaleCompleted] = []
        self.app.state.event_bus.subscribe(SaleCompleted, self.emitted_sales.append)

    def tearDown(self) -> None:
        self.app.state.plugin_conn.close()
        self.conn.close()
        self._tmp.cleanup()

    def test_products_crud_search_barcode_and_cost_hidden_in_get(self) -> None:
        # Create product via API.
        created = self.client.post(
            "/api/products",
            json={
                "barcode": "7441005000011",
                "name": "Café Molido 500g",
                "price_crc": 3200,
                "cost_crc": 2100,
            },
        )
        self.assertEqual(created.status_code, 201)
        product_id = created.json()["id"]
        self.assertEqual(created.json()["price_crc"], 3200)

        # Duplicate barcode -> 409.
        dup = self.client.post(
            "/api/products",
            json={
                "barcode": "7441005000011",
                "name": "Duplicado",
                "price_crc": 1000,
            },
        )
        self.assertEqual(dup.status_code, 409)

        # Float or bool price_crc rejected -> 422.
        for bad_price in (1250.5, 1250.0, True, "1250"):
            bad = self.client.post(
                "/api/products",
                json={
                    "barcode": f"BAD-{bad_price}",
                    "name": "Malo",
                    "price_crc": bad_price,
                },
            )
            self.assertEqual(bad.status_code, 422)

        # Create inactive product.
        self.client.post(
            "/api/products",
            json={
                "barcode": "7441005000099",
                "name": "Café Descontinuado",
                "price_crc": 2500,
                "active": False,
            },
        )

        # GET list hides cost_crc and defaults to active_only=true.
        listing = self.client.get("/api/products")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.json()), 1)
        self.assertNotIn("cost_crc", listing.json()[0])

        all_listing = self.client.get("/api/products", params={"active_only": False})
        self.assertEqual(all_listing.status_code, 200)
        self.assertEqual(len(all_listing.json()), 2)

        # Search by query string.
        search = self.client.get("/api/products", params={"q": "molido"})
        self.assertEqual(search.status_code, 200)
        self.assertEqual([item["id"] for item in search.json()], [product_id])

        # Lookup by barcode (ensuring route is not shadowed by /{product_id}).
        by_barcode = self.client.get("/api/products/barcode/7441005000011")
        self.assertEqual(by_barcode.status_code, 200)
        self.assertEqual(by_barcode.json()["id"], product_id)
        self.assertNotIn("cost_crc", by_barcode.json())

        missing_barcode = self.client.get("/api/products/barcode/0000000000")
        self.assertEqual(missing_barcode.status_code, 404)

        # Lookup by id.
        by_id = self.client.get(f"/api/products/{product_id}")
        self.assertEqual(by_id.status_code, 200)
        self.assertEqual(by_id.json()["barcode"], "7441005000011")
        self.assertNotIn("cost_crc", by_id.json())

        missing_id = self.client.get("/api/products/99999")
        self.assertEqual(missing_id.status_code, 404)

        # Phase 2 image upload endpoint still works unchanged.
        img_resp = self.client.put(
            f"/api/products/{product_id}/image",
            files={"file": ("cafe.png", MINIMAL_PNG, "image/png")},
        )
        self.assertEqual(img_resp.status_code, 200)
        self.assertTrue(img_resp.json()["image_url"].startswith("/media/products/"))

    def test_payment_methods_endpoint(self) -> None:
        enabled = self.client.get("/api/payment-methods")
        self.assertEqual(enabled.status_code, 200)
        self.assertEqual(
            [m["code"] for m in enabled.json()], ["cash", "sinpe", "credit"]
        )

        all_methods = self.client.get(
            "/api/payment-methods", params={"enabled_only": False}
        )
        self.assertEqual(all_methods.status_code, 200)
        by_code = {m["code"]: m for m in all_methods.json()}
        self.assertEqual(set(by_code.keys()), {"cash", "sinpe", "credit", "card"})
        self.assertFalse(by_code["card"]["enabled"])
        self.assertTrue(by_code["credit"]["requires_customer"])

    def test_sales_endpoints_cash_sinpe_items_credit_and_receipt(self) -> None:
        p1 = self.client.post(
            "/api/products",
            json={
                "barcode": "7441008000011",
                "name": "Leche Entera 1L",
                "price_crc": 1050,
            },
        ).json()
        p2 = self.client.post(
            "/api/products",
            json={
                "barcode": "7441008000028",
                "name": "Pan Dulce",
                "price_crc": 700,
            },
        ).json()

        # 1) Cash sale by items: 2 * 1050 + 1 * 700 = 2800 CRC.
        cash_resp = self.client.post(
            "/api/sales",
            json={
                "items": [
                    {"barcode": p1["barcode"], "quantity": 2},
                    {"product_id": p2["id"], "quantity": 1},
                ],
                "payments": [{"payment_method_code": "cash", "amount_crc": 2800}],
            },
        )
        self.assertEqual(cash_resp.status_code, 201)
        cash_body = cash_resp.json()
        self.assertEqual(cash_body["total_crc"], 2800)
        self.assertEqual(cash_body["receipt"]["total_crc"], 2800)
        self.assertEqual(len(cash_body["receipt"]["items"]), 2)
        self.assertIn("Efectivo", cash_body["receipt"]["summary_text"])

        # 2) SINPE sale with explicit integer CRC amounts and reference.
        sinpe_resp = self.client.post(
            "/api/sales",
            json={
                "subtotal_crc": 1750,
                "total_crc": 1750,
                "payments": [
                    {
                        "payment_method_code": "sinpe",
                        "amount_crc": 1750,
                        "reference": "SINPE-2026-42",
                    }
                ],
            },
        )
        self.assertEqual(sinpe_resp.status_code, 201)
        sinpe_id = sinpe_resp.json()["id"]
        self.assertEqual(
            sinpe_resp.json()["payments"][0]["reference"], "SINPE-2026-42"
        )

        # 3) Reject card (disabled in v1).
        card_resp = self.client.post(
            "/api/sales",
            json={
                "subtotal_crc": 1000,
                "total_crc": 1000,
                "payments": [{"payment_method_code": "card", "amount_crc": 1000}],
            },
        )
        self.assertEqual(card_resp.status_code, 400)

        # 4) Reject credit without customer_id.
        credit_no_customer = self.client.post(
            "/api/sales",
            json={
                "subtotal_crc": 1000,
                "total_crc": 1000,
                "payments": [{"payment_method_code": "credit", "amount_crc": 1000}],
            },
        )
        self.assertEqual(credit_no_customer.status_code, 400)

        # 5) Reject non-integer CRC amounts & unknown extra fields.
        float_resp = self.client.post(
            "/api/sales",
            json={
                "subtotal_crc": 1000,
                "total_crc": 1000,
                "payments": [{"payment_method_code": "cash", "amount_crc": 1000.5}],
            },
        )
        self.assertEqual(float_resp.status_code, 422)

        bool_resp = self.client.post(
            "/api/sales",
            json={
                "subtotal_crc": 1,
                "total_crc": 1,
                "payments": [{"payment_method_code": "cash", "amount_crc": True}],
            },
        )
        self.assertEqual(bool_resp.status_code, 422)

        extra_field_resp = self.client.post(
            "/api/sales",
            json={
                "subtotal_crc": 1000,
                "total_crc": 1000,
                "payments": [{"payment_method_code": "cash", "amount_crc": 1000}],
                "unknown_field": True,
            },
        )
        self.assertEqual(extra_field_resp.status_code, 422)

        # 6) Credit sale with valid customer_id succeeds (within limit).
        customer = self.customers.create(
            name="Ana Solís",
            phone="8888-3333",
            credit_limit_crc=5000,
            balance_crc=0,
        )
        credit_ok = self.client.post(
            "/api/sales",
            json={
                "subtotal_crc": 2000,
                "total_crc": 2000,
                "customer_id": customer.id,
                "payments": [{"payment_method_code": "credit", "amount_crc": 2000}],
            },
        )
        self.assertEqual(credit_ok.status_code, 201)
        self.assertEqual(credit_ok.json()["receipt"]["customer"]["name"], "Ana Solís")

        # 7) Exceeding credit limit returns 409 with exceeded_by_crc (Phase 4 contract).
        credit_over = self.client.post(
            "/api/sales",
            json={
                "subtotal_crc": 4000,
                "total_crc": 4000,
                "customer_id": customer.id,
                "payments": [{"payment_method_code": "credit", "amount_crc": 4000}],
            },
        )
        self.assertEqual(credit_over.status_code, 409)
        self.assertEqual(credit_over.json()["detail"]["exceeded_by_crc"], 1000)

        # 8) SaleCompleted event fired only for the 3 committed sales.
        self.assertEqual(len(self.emitted_sales), 3)

        # 9) GET list, detail, and receipt (JSON and plain text).
        recent = self.client.get("/api/sales")
        self.assertEqual(recent.status_code, 200)
        self.assertEqual(len(recent.json()), 3)

        detail = self.client.get(f"/api/sales/{sinpe_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["total_crc"], 1750)

        receipt_json = self.client.get(f"/api/sales/{sinpe_id}/receipt")
        self.assertEqual(receipt_json.status_code, 200)
        self.assertEqual(receipt_json.json()["sale_id"], sinpe_id)
        self.assertEqual(receipt_json.json()["payments"][0]["label"], "SINPE Móvil")

        receipt_txt = self.client.get(
            f"/api/sales/{sinpe_id}/receipt", params={"format": "text"}
        )
        self.assertEqual(receipt_txt.status_code, 200)
        self.assertTrue(receipt_txt.headers["content-type"].startswith("text/plain"))
        self.assertIn("SINPE-2026-42", receipt_txt.text)

        self.assertEqual(self.client.get("/api/sales/99999").status_code, 404)
        self.assertEqual(self.client.get("/api/sales/99999/receipt").status_code, 404)


if __name__ == "__main__":
    unittest.main()
