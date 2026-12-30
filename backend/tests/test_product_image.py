"""Unit tests for configurable product image storage and PUT /api/products/{id}/image."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.api.storage import (
    ImageTooLargeError,
    ImageValidationError,
    MediaStorage,
    upload_product_image,
)
from app.core import (
    NotFoundError,
    PaymentLineInput,
    ProductRepository,
    SaleRepository,
    connect,
    init_db,
)

_HAS_FASTAPI = (
    importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("httpx") is not None
    and importlib.util.find_spec("multipart") is not None
)

# Minimal valid magic-byte payloads for JPEG, PNG, and WebP.
MINIMAL_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake-png-bytes"
MINIMAL_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIFfake-jpeg-bytes"
MINIMAL_WEBP = b"RIFF\x18\x00\x00\x00WEBPVP8 fake-webp"


class Phase2ProductImageTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "pos.db"
        self.media_dir = Path(self._tmp.name) / "custom_media"
        init_db(self.db_path)
        self.conn = connect(self.db_path)
        self.products = ProductRepository(self.conn)
        self.sales = SaleRepository(self.conn)
        self.storage = MediaStorage(
            media_dir=self.media_dir,
            url_prefix="/media",
            max_bytes=1024,
        )

    def tearDown(self) -> None:
        self.conn.close()
        self._tmp.cleanup()

    def test_upload_and_replace_image_without_affecting_prices_or_sales(self) -> None:
        # Import/create product initially without photo, then record a sale.
        product = self.products.create(
            barcode="7441009000011",
            name="Pan Cuadrado",
            price_crc=1500,
            cost_crc=1000,
            image_url=None,
        )
        sale, payments = self.sales.create_sale(
            subtotal_crc=1500,
            total_crc=1500,
            payments=[PaymentLineInput("cash", 1500)],
        )

        # Attach initial PNG image.
        updated_1 = upload_product_image(
            conn=self.conn,
            storage=self.storage,
            product_id=product.id,
            data=MINIMAL_PNG,
            content_type="image/png",
            filename="pan.png",
        )
        assert updated_1.image_url is not None
        self.assertTrue(updated_1.image_url.startswith("/media/products/product_"))
        self.assertTrue(updated_1.image_url.endswith(".png"))
        self.assertEqual(updated_1.price_crc, 1500)
        self.assertEqual(updated_1.cost_crc, 1000)
        self.assertEqual(updated_1.name, "Pan Cuadrado")

        first_file = self.storage.resolve_managed_path(updated_1.image_url)
        assert first_file is not None
        self.assertTrue(first_file.is_file())
        self.assertEqual(first_file.read_bytes(), MINIMAL_PNG)

        # Replace with JPEG image; previous file must be removed cleanly.
        updated_2 = upload_product_image(
            conn=self.conn,
            storage=self.storage,
            product_id=product.id,
            data=MINIMAL_JPEG,
            content_type="image/jpeg",
            filename="pan_nuevo.jpg",
        )
        assert updated_2.image_url is not None
        self.assertTrue(updated_2.image_url.endswith(".jpg"))
        self.assertNotEqual(updated_2.image_url, updated_1.image_url)

        second_file = self.storage.resolve_managed_path(updated_2.image_url)
        assert second_file is not None
        self.assertTrue(second_file.is_file())
        self.assertFalse(first_file.exists())

        # Existing sale remains intact.
        stored_sale = self.sales.get_by_id(sale.id)
        assert stored_sale is not None
        self.assertEqual(stored_sale[0].total_crc, 1500)
        self.assertEqual(stored_sale[1], payments)

    def test_webp_and_configurable_env_storage(self) -> None:
        env_dir = Path(self._tmp.name) / "env_media"
        with patch.dict(
            "os.environ",
            {
                "POS_MEDIA_DIR": str(env_dir),
                "POS_MEDIA_URL_PREFIX": "assets/media/",
                "POS_MAX_IMAGE_BYTES": "2048",
            },
        ):
            storage = MediaStorage.from_env()

        self.assertEqual(storage.media_dir, env_dir.resolve())
        self.assertEqual(storage.url_prefix, "/assets/media")
        self.assertEqual(storage.max_bytes, 2048)

        product = self.products.create(
            barcode="7441009000022", name="Yuca", price_crc=600
        )
        updated = upload_product_image(
            conn=self.conn,
            storage=storage,
            product_id=product.id,
            data=MINIMAL_WEBP,
            content_type="image/webp",
            filename="yuca.webp",
        )
        assert updated.image_url is not None
        self.assertTrue(updated.image_url.startswith("/assets/media/products/"))
        self.assertTrue(updated.image_url.endswith(".webp"))

    def test_validation_rejects_bad_files_and_missing_product_writes_nothing(self) -> None:
        # Missing product fails BEFORE writing any file.
        with self.assertRaises(NotFoundError):
            upload_product_image(
                conn=self.conn,
                storage=self.storage,
                product_id=99999,
                data=MINIMAL_PNG,
                content_type="image/png",
                filename="ghost.png",
            )
        self.assertFalse(self.storage.products_dir.exists())

        product = self.products.create(
            barcode="7441009000033", name="Sal", price_crc=400
        )

        # Empty payload.
        with self.assertRaises(ImageValidationError):
            upload_product_image(
                conn=self.conn,
                storage=self.storage,
                product_id=product.id,
                data=b"",
                content_type="image/png",
                filename="empty.png",
            )

        # Oversized payload.
        with self.assertRaises(ImageTooLargeError):
            upload_product_image(
                conn=self.conn,
                storage=self.storage,
                product_id=product.id,
                data=MINIMAL_PNG + b"x" * 2048,
                content_type="image/png",
                filename="big.png",
            )

        # Fake PNG with wrong magic bytes.
        with self.assertRaises(ImageValidationError):
            upload_product_image(
                conn=self.conn,
                storage=self.storage,
                product_id=product.id,
                data=b"<svg>not a png</svg>",
                content_type="image/png",
                filename="fake.png",
            )

        # Mismatched declared MIME vs real content.
        with self.assertRaises(ImageValidationError):
            upload_product_image(
                conn=self.conn,
                storage=self.storage,
                product_id=product.id,
                data=MINIMAL_JPEG,
                content_type="image/png",
                filename="mismatch.png",
            )

        # Path traversal URL must never resolve or delete outside products_dir.
        self.assertIsNone(
            self.storage.resolve_managed_path("/media/products/../../pos.db")
        )
        self.assertFalse(self.storage.delete_by_url("/media/products/../../pos.db"))
        self.assertTrue(self.db_path.is_file())

    def test_cleans_up_new_file_if_db_update_fails(self) -> None:
        product = self.products.create(
            barcode="7441009000044", name="Harina", price_crc=950
        )
        with patch.object(
            ProductRepository,
            "update_image_url",
            side_effect=RuntimeError("db write failed"),
        ):
            with self.assertRaises(RuntimeError):
                upload_product_image(
                    conn=self.conn,
                    storage=self.storage,
                    product_id=product.id,
                    data=MINIMAL_PNG,
                    content_type="image/png",
                    filename="harina.png",
                )

        remaining = list(self.storage.products_dir.glob("*")) if self.storage.products_dir.exists() else []
        self.assertEqual(remaining, [])

    @unittest.skipUnless(
        _HAS_FASTAPI, "Requiere fastapi, httpx y python-multipart instalados"
    )
    def test_fastapi_put_product_image_endpoint(self) -> None:
        from fastapi.testclient import TestClient

        from app.api.app import create_app

        app = create_app(
            db_path=self.db_path,
            media_storage=self.storage,
            enabled_plugins=["excel_importer"],
        )
        client = TestClient(app)

        product = self.products.create(
            barcode="7441009000055", name="Mantequilla", price_crc=1800
        )

        # 200 OK on valid upload.
        resp = client.put(
            f"/api/products/{product.id}/image",
            files={"file": ("mantequilla.png", MINIMAL_PNG, "image/png")},
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["id"], product.id)
        self.assertTrue(body["image_url"].startswith("/media/products/"))

        # 404 on unknown product.
        missing = client.put(
            "/api/products/99999/image",
            files={"file": ("x.png", MINIMAL_PNG, "image/png")},
        )
        self.assertEqual(missing.status_code, 404)

        # 400 on invalid image bytes.
        bad = client.put(
            f"/api/products/{product.id}/image",
            files={"file": ("bad.png", b"not-an-image", "image/png")},
        )
        self.assertEqual(bad.status_code, 400)
        app.state.plugin_conn.close()


if __name__ == "__main__":
    unittest.main()
