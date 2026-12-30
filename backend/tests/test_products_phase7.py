"""Tests for strict product inventory fields and v2.1 schema migration."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest

from app.core import (
    ProductRepository,
    apply_migrations,
    connect,
    get_schema_version,
)

_HAS_FASTAPI = (
    importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("httpx") is not None
    and importlib.util.find_spec("multipart") is not None
)


class ProductInventoryMigrationTests(unittest.TestCase):
    def test_legacy_catalog_preflight_rejects_zero_price_without_modification(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            """
            CREATE TABLE products (
                id INTEGER PRIMARY KEY,
                barcode TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                price_crc INTEGER NOT NULL CHECK (price_crc >= 0),
                cost_crc INTEGER,
                image_url TEXT,
                active INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO products
                (id, barcode, name, price_crc, cost_crc, active, updated_at)
            VALUES (1, 'zero-price', 'Precio pendiente', 0, NULL, 1, '2026-01-01')
            """
        )
        conn.execute("PRAGMA user_version = 2")

        with self.assertRaisesRegex(RuntimeError, "zero-price"):
            apply_migrations(conn)

        self.assertEqual(get_schema_version(conn), 2)
        row = conn.execute(
            "SELECT price_crc, cost_crc FROM products"
        ).fetchone()
        self.assertEqual((row["price_crc"], row["cost_crc"]), (0, None))
        conn.close()

    def test_v3_migration_backfills_cost_stock_and_favorites(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pos.db"
            conn = connect(path)
            conn.execute(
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
                )
                """
            )
            conn.execute(
                """
                INSERT INTO products
                    (barcode, name, price_crc, cost_crc, updated_at)
                VALUES ('existing-1', 'Producto existente', 150, NULL, '2026-01-01')
                """
            )
            conn.commit()
            conn.execute("PRAGMA user_version = 2")

            self.assertEqual(apply_migrations(conn), 3)
            migrated = ProductRepository(conn).get_by_id(1)
            assert migrated is not None
            self.assertEqual(migrated.cost_crc, 0)
            self.assertEqual(migrated.stock_qty, 0)
            self.assertFalse(migrated.is_favorite)
            conn.close()

    @unittest.skipUnless(
        _HAS_FASTAPI, "Requiere fastapi, httpx y python-multipart instalados"
    )
    def test_inventory_endpoints_validate_fields_and_hide_cost_from_caja(self) -> None:
        from fastapi.testclient import TestClient

        from app.api.app import create_app
        from app.api.storage import MediaStorage

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db_path = root / "pos.db"
            app = create_app(
                db_path=db_path,
                media_storage=MediaStorage(root / "media"),
                enabled_plugins=["excel_importer"],
            )
            client = TestClient(app)
            try:
                first = client.post(
                    "/api/products",
                    json={
                        "barcode": "favorite-1",
                        "name": "Favorito",
                        "price_crc": 125,
                        "is_favorite": True,
                        "favorite_order": 2,
                    },
                )
                second = client.post(
                    "/api/products",
                    json={
                        "barcode": "favorite-2",
                        "name": "Otro favorito",
                        "price_crc": 200,
                        "cost_crc": 75,
                        "stock_qty": 4,
                        "is_favorite": True,
                        "favorite_order": 1,
                    },
                )
                self.assertEqual(first.status_code, 201)
                self.assertEqual(second.status_code, 201)
                first_id = first.json()["id"]
                second_id = second.json()["id"]
                self.assertEqual(first.json()["cost_crc"], 0)
                self.assertEqual(
                    client.post(
                        "/api/products",
                        json={
                            "barcode": "zero-price",
                            "name": "Precio cero",
                            "price_crc": 0,
                        },
                    ).status_code,
                    422,
                )

                caja = client.get("/api/products")
                self.assertNotIn("cost_crc", str(caja.json()))
                inventory = client.get("/api/products/inventory")
                self.assertEqual(inventory.json()[0]["cost_crc"], 0)
                self.assertEqual(inventory.json()[1]["stock_qty"], 4)
                favorites = client.get("/api/products/favorites")
                self.assertEqual(
                    [item["id"] for item in favorites.json()],
                    [second_id, first_id],
                )

                for field in ("price_crc", "cost_crc", "stock_qty"):
                    for invalid in (True, 1.5, "10"):
                        response = client.patch(
                            f"/api/products/{first_id}",
                            json={field: invalid},
                        )
                        self.assertEqual(response.status_code, 422, (field, invalid))
                self.assertEqual(
                    client.patch(
                        f"/api/products/{first_id}", json={"price_crc": 0}
                    ).status_code,
                    422,
                )
                self.assertEqual(
                    client.patch(
                        f"/api/products/{first_id}", json={"stock_qty": -1}
                    ).status_code,
                    422,
                )
                self.assertEqual(
                    client.patch(
                        f"/api/products/{first_id}", json={"cost_crc": -1}
                    ).status_code,
                    422,
                )

                duplicate = client.patch(
                    f"/api/products/{first_id}", json={"barcode": "favorite-2"}
                )
                self.assertEqual(duplicate.status_code, 409)
                inactive = client.patch(
                    f"/api/products/{second_id}",
                    json={"is_active": False, "is_favorite": True},
                )
                self.assertFalse(inactive.json()["is_active"])
                self.assertEqual(
                    [item["id"] for item in client.get("/api/products/favorites").json()],
                    [first_id],
                )

                uploaded = client.put(
                    f"/api/products/{first_id}/image",
                    files={
                        "file": (
                            "preview.png",
                            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRtest",
                            "image/png",
                        )
                    },
                )
                self.assertEqual(uploaded.status_code, 200)
                image_path = app.state.media_storage.resolve_managed_path(
                    uploaded.json()["image_url"]
                )
                self.assertIsNotNone(image_path)
                self.assertTrue(image_path.is_file())
                removed = client.delete(f"/api/products/{first_id}/image")
                self.assertEqual(removed.status_code, 200)
                self.assertIsNone(removed.json()["image_url"])
                self.assertFalse(image_path.exists())
            finally:
                app.state.plugin_conn.close()
                client.close()


if __name__ == "__main__":
    unittest.main()
