from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest


_HAS_API_TEST_DEPS = all(
    importlib.util.find_spec(module) is not None
    for module in ("fastapi", "httpx", "multipart")
)


@unittest.skipUnless(_HAS_API_TEST_DEPS, "Requiere fastapi, httpx y python-multipart")
class Phase6CatalogApiTests(unittest.TestCase):
    def setUp(self) -> None:
        from fastapi.testclient import TestClient

        from app.api.app import create_app
        from app.api.storage import MediaStorage

        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.app = create_app(
            db_path=root / "pos.db",
            media_storage=MediaStorage(media_dir=root / "media"),
            enabled_plugins=["excel_importer"],
        )
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.app.state.plugin_conn.close()
        self._tmp.cleanup()

    def test_import_preview_apply_and_price_edit(self) -> None:
        content = (
            "barcode,name,price_crc,cost_crc\n"
            "7441009000011,Arroz,1200,800\n"
        ).encode()
        preview = self.client.post(
            "/api/catalog/import/preview",
            files={"file": ("catalogo.csv", content, "text/csv")},
        )
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.json()["summary"]["create_count"], 1)
        self.assertTrue(preview.json()["summary"]["can_apply"])
        self.assertEqual(self.client.get("/api/products").json(), [])

        applied = self.client.post(
            "/api/catalog/import/apply",
            files={"file": ("catalogo.csv", content, "text/csv")},
        )
        self.assertEqual(applied.status_code, 200)
        self.assertEqual(applied.json()["created_count"], 1)
        product = self.client.get("/api/products").json()[0]

        changed = self.client.put(
            f"/api/products/{product['id']}", json={"price_crc": 1350}
        )
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()["price_crc"], 1350)
        self.assertEqual(changed.json()["cost_crc"], 800)

    def test_import_errors_and_price_validation_are_reported(self) -> None:
        invalid_csv = b"barcode,name,price_crc\n7441009000022,Bad,9.5\n"
        preview = self.client.post(
            "/api/catalog/import/preview",
            files={"file": ("catalogo.csv", invalid_csv, "text/csv")},
        )
        self.assertEqual(preview.status_code, 200)
        self.assertFalse(preview.json()["summary"]["can_apply"])

        rejected = self.client.post(
            "/api/catalog/import/apply",
            files={"file": ("catalogo.csv", invalid_csv, "text/csv")},
        )
        self.assertEqual(rejected.status_code, 422)
        self.assertIn("preview", rejected.json()["detail"])

        self.assertEqual(
            self.client.put("/api/products/999", json={"price_crc": 1}).status_code,
            404,
        )
        self.assertEqual(
            self.client.put("/api/products/1", json={"price_crc": 1.5}).status_code,
            422,
        )


if __name__ == "__main__":
    unittest.main()
