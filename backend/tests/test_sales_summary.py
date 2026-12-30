"""API tests for sales summaries and Costa Rica local-date filtering."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest

from app.core import PaymentLineInput, SaleItemInput

_HAS_FASTAPI = (
    importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("httpx") is not None
    and importlib.util.find_spec("multipart") is not None
)


@unittest.skipUnless(
    _HAS_FASTAPI, "Requiere fastapi, httpx y python-multipart instalados"
)
class SalesSummaryApiTests(unittest.TestCase):
    def setUp(self) -> None:
        from fastapi.testclient import TestClient

        from app.api.app import create_app
        from app.api.storage import MediaStorage
        from app.core import (
            CustomerRepository,
            ProductRepository,
            SaleService,
            connect,
        )

        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "pos.db"
        self.app = create_app(
            db_path=self.db_path,
            media_storage=MediaStorage(media_dir=Path(self._tmp.name) / "media"),
            enabled_plugins=["excel_importer"],
        )
        self.client = TestClient(self.app)
        self.conn = connect(self.db_path)
        products = ProductRepository(self.conn)
        self.rice = products.create(
            barcode="7441001000011",
            name="Arroz",
            price_crc=1500,
            cost_crc=1200,
        )
        self.beans = products.create(
            barcode="7441001000028",
            name="Frijoles",
            price_crc=500,
            cost_crc=300,
        )
        self.customer = CustomerRepository(self.conn).create(
            name="Cliente de prueba",
            phone="88881234",
            credit_limit_crc=0,
        )
        self.sales = SaleService(self.conn)

    def tearDown(self) -> None:
        self.conn.close()
        self.app.state.plugin_conn.close()
        self._tmp.cleanup()

    def _create_sale(
        self,
        *,
        created_at: str,
        product_id: int,
        quantity: int,
        total_crc: int,
        payments: list[tuple[str, int]],
        customer_id: int | None = None,
    ) -> int:
        sale, _, _ = self.sales.create_sale(
            items=[
                SaleItemInput(
                    product_id=product_id,
                    barcode=None,
                    quantity=quantity,
                )
            ],
            payments=[
                self._payment_line(method, amount)
                for method, amount in payments
            ],
            total_crc=total_crc,
            subtotal_crc=total_crc,
            customer_id=customer_id,
            confirm_credit_override=customer_id is not None,
            created_at=created_at,
        )
        return sale.id

    @staticmethod
    def _payment_line(method: str, amount: int) -> PaymentLineInput:
        return PaymentLineInput(payment_method_code=method, amount_crc=amount)

    def test_summary_and_list_filter_use_costa_rica_calendar_days(self) -> None:
        before_start = self._create_sale(
            created_at="2025-01-01T05:59:59+00:00",
            product_id=self.beans.id,
            quantity=1,
            total_crc=500,
            payments=[("cash", 500)],
        )
        first_in_day = self._create_sale(
            created_at="2025-01-01T06:00:00+00:00",
            product_id=self.rice.id,
            quantity=2,
            total_crc=3000,
            payments=[("cash", 1000), ("sinpe", 500), ("credit", 1500)],
            customer_id=self.customer.id,
        )
        last_in_day = self._create_sale(
            created_at="2025-01-02T05:59:59+00:00",
            product_id=self.beans.id,
            quantity=1,
            total_crc=500,
            payments=[("cash", 500)],
        )
        after_end = self._create_sale(
            created_at="2025-01-02T06:00:00+00:00",
            product_id=self.beans.id,
            quantity=1,
            total_crc=500,
            payments=[("cash", 500)],
        )

        without_items = self.client.get(
            "/api/sales/summary", params={"from_date": "2025-01-01"}
        )
        self.assertEqual(without_items.status_code, 200)
        payload = without_items.json()
        self.assertEqual(set(payload), {"summary"})
        self.assertEqual(
            payload["summary"],
            {
                "sales_count": 2,
                "total_crc": 3500,
                "avg_ticket_crc": 1750,
                "by_payment_method": {
                    "cash_crc": 1500,
                    "sinpe_crc": 500,
                    "credit_crc": 1500,
                },
                "by_day": [
                    {
                        "date": "2025-01-01",
                        "sales_count": 2,
                        "total_crc": 3500,
                    }
                ],
            },
        )

        with_items = self.client.get(
            "/api/sales/summary",
            params={
                "from_date": "2025-01-01",
                "to_date": "2025-01-01",
                "include_items": "true",
            },
        )
        self.assertEqual(with_items.status_code, 200)
        details = with_items.json()["detail"]
        self.assertEqual(
            {detail["sale_id"] for detail in details},
            {first_in_day, last_in_day},
        )
        credit_detail = next(
            detail for detail in details if detail["sale_id"] == first_in_day
        )
        self.assertEqual(credit_detail["created_at"], "2025-01-01T00:00:00-06:00")
        self.assertEqual(credit_detail["payment_method"], "cash + sinpe + credit")
        self.assertEqual(credit_detail["customer_name"], "Cliente de prueba")
        self.assertEqual(credit_detail["total_crc"], 3000)
        self.assertEqual(
            credit_detail["items"],
            [
                {
                    "barcode": self.rice.barcode,
                    "name": "Arroz",
                    "qty": 2,
                    "unit_price_crc": 1500,
                    "line_total_crc": 3000,
                }
            ],
        )
        self.assertNotIn("cost_crc", str(with_items.json()))

        listed = self.client.get(
            "/api/sales", params={"from_date": "2025-01-01"}
        )
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(
            {sale["id"] for sale in listed.json()},
            {first_in_day, last_in_day},
        )
        self.assertNotIn(before_start, {sale["id"] for sale in listed.json()})
        self.assertNotIn(after_end, {sale["id"] for sale in listed.json()})

        two_day_range = self.client.get(
            "/api/sales/summary",
            params={"from_date": "2025-01-01", "to_date": "2025-01-02"},
        )
        self.assertEqual(two_day_range.status_code, 200)
        range_summary = two_day_range.json()["summary"]
        self.assertEqual(range_summary["sales_count"], 3)
        self.assertEqual(range_summary["total_crc"], 4000)
        self.assertEqual(
            range_summary["by_day"],
            [
                {"date": "2025-01-01", "sales_count": 2, "total_crc": 3500},
                {"date": "2025-01-02", "sales_count": 1, "total_crc": 500},
            ],
        )
        ranged_sales = self.client.get(
            "/api/sales",
            params={"from_date": "2025-01-01", "to_date": "2025-01-02"},
        )
        self.assertEqual(
            {sale["id"] for sale in ranged_sales.json()},
            {first_in_day, last_in_day, after_end},
        )

    def test_invalid_sales_date_range_is_rejected(self) -> None:
        response = self.client.get(
            "/api/sales/summary",
            params={"from_date": "2025-01-02", "to_date": "2025-01-01"},
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
