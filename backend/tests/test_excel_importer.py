"""Unit tests for the .xlsx/.csv catalog importer plugin (Phase 2)."""

from __future__ import annotations

import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.sax.saxutils import escape
import zipfile

from app.core import ProductRepository, connect, init_db
from app.plugins.excel_importer import (
    CatalogImporter,
    ImportFileError,
    ImportValidationError,
)


def _col_index_to_letters(idx: int) -> str:
    letters = ""
    num = idx + 1
    while num > 0:
        num, rem = divmod(num - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return letters


def build_xlsx_bytes(
    rows: list[list[object]],
    *,
    use_shared_strings: bool = True,
    sheet_filename: str = "sheet1.xml",
) -> bytes:
    """Create a valid minimal OOXML .xlsx file in memory using stdlib only."""
    shared_strings: list[str] = []
    shared_index: dict[str, int] = {}

    def _add_shared(text: str) -> int:
        if text not in shared_index:
            shared_index[text] = len(shared_strings)
            shared_strings.append(text)
        return shared_index[text]

    row_xml_parts: list[str] = []
    for r_idx, row in enumerate(rows, start=1):
        cell_xml_parts: list[str] = []
        for c_idx, value in enumerate(row):
            if value is None:
                continue
            ref = f"{_col_index_to_letters(c_idx)}{r_idx}"
            if isinstance(value, bool):
                cell_xml_parts.append(
                    f'<c r="{ref}" t="b"><v>{1 if value else 0}</v></c>'
                )
            elif isinstance(value, (int, float)):
                cell_xml_parts.append(f'<c r="{ref}"><v>{value}</v></c>')
            else:
                text = str(value)
                if use_shared_strings:
                    s_idx = _add_shared(text)
                    cell_xml_parts.append(f'<c r="{ref}" t="s"><v>{s_idx}</v></c>')
                else:
                    cell_xml_parts.append(
                        f'<c r="{ref}" t="inlineStr"><is><t>{escape(text)}</t></is></c>'
                    )
        row_xml_parts.append(f'<row r="{r_idx}">{"".join(cell_xml_parts)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xml_parts)}</sheetData>'
        "</worksheet>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="Catalogo" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/{sheet_filename}"/>'
        "</Relationships>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        "</Types>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        zf.writestr(f"xl/worksheets/{sheet_filename}", sheet_xml)
        if use_shared_strings:
            si_parts = [f"<si><t>{escape(s)}</t></si>" for s in shared_strings]
            sst_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                f'count="{len(si_parts)}" uniqueCount="{len(si_parts)}">'
                f'{"".join(si_parts)}'
                "</sst>"
            )
            zf.writestr("xl/sharedStrings.xml", sst_xml)
    return buf.getvalue()


class Phase2ExcelImporterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "pos.db"
        init_db(self.db_path)
        self.conn = connect(self.db_path)
        self.products = ProductRepository(self.conn)
        self.importer = CatalogImporter(self.conn)

    def tearDown(self) -> None:
        self.conn.close()
        self._tmp.cleanup()

    def test_csv_preview_and_apply_without_photos(self) -> None:
        # Existing product with a photo and cost to verify preservation on update.
        existing = self.products.create(
            barcode="7441001000011",
            name="Arroz Viejo 1kg",
            price_crc=1200,
            cost_crc=900,
            image_url="/media/products/arroz.png",
        )
        # Same-value product to verify unchanged classification.
        self.products.create(
            barcode="7441001000033",
            name="Frijoles Rojos",
            price_crc=1450,
            cost_crc=1000,
        )

        csv_content = (
            "\ufeffbarcode,name,price_crc,cost_crc\n"
            "7441001000011,Arroz Tío Pelón 1kg,1350,950\n"
            "7441001000022,Leche Dos Pinos 1L,1050,\n"
            "7441001000033,Frijoles Rojos,1450,1000\n"
        ).encode("utf-8")

        preview = self.importer.preview(csv_content, filename="catalogo.csv")
        self.assertTrue(preview.can_apply)
        self.assertEqual(preview.create_count, 1)
        self.assertEqual(preview.update_count, 1)
        self.assertEqual(preview.unchanged_count, 1)
        self.assertEqual(preview.error_count, 0)
        self.assertIsNone(preview.creates[0].image_url)
        self.assertEqual(preview.updates[0].image_url, "/media/products/arroz.png")

        # Preview must NOT write to SQLite.
        self.assertIsNone(self.products.get_by_barcode("7441001000022"))
        still_old = self.products.get_by_id(existing.id)
        assert still_old is not None
        self.assertEqual(still_old.price_crc, 1200)

        # Apply commits create & update in transaction.
        result = self.importer.apply(csv_content, filename="catalogo.csv")
        self.assertEqual(result.created_count, 1)
        self.assertEqual(result.updated_count, 1)
        self.assertEqual(result.unchanged_count, 1)
        self.assertEqual(result.error_count, 0)

        created = self.products.get_by_barcode("7441001000022")
        assert created is not None
        self.assertEqual(created.price_crc, 1050)
        self.assertEqual(created.cost_crc, 0)
        self.assertIsNone(created.image_url)

        updated = self.products.get_by_id(existing.id)
        assert updated is not None
        self.assertEqual(updated.name, "Arroz Tío Pelón 1kg")
        self.assertEqual(updated.price_crc, 1350)
        self.assertEqual(updated.cost_crc, 950)
        # Photo MUST be preserved on re-import.
        self.assertEqual(updated.image_url, "/media/products/arroz.png")

    def test_csv_semicolon_without_cost_column_preserves_existing_cost(self) -> None:
        existing = self.products.create(
            barcode="7441002000011",
            name="Café 1820",
            price_crc=2500,
            cost_crc=1800,
        )
        csv_bytes = (
            "BARCODE;NAME;PRICE_CRC\n"
            "7441002000011;Café 1820 Clásico;2600\n"
            "7441002000022;Azúcar Doña María 1kg;950\n"
        ).encode("utf-8")

        preview = self.importer.preview(csv_bytes, filename="precios.csv")
        self.assertFalse(preview.has_cost_column)
        self.assertEqual(preview.create_count, 1)
        self.assertEqual(preview.update_count, 1)

        self.importer.apply(csv_bytes, filename="precios.csv")
        updated = self.products.get_by_id(existing.id)
        assert updated is not None
        self.assertEqual(updated.price_crc, 2600)
        self.assertEqual(updated.cost_crc, 1800)

        created = self.products.get_by_barcode("7441002000022")
        assert created is not None
        self.assertEqual(created.cost_crc, 0)
        self.assertIsNone(created.image_url)

    def test_xlsx_shared_strings_and_inline_strings_and_sparse_cells(self) -> None:
        xlsx_shared = build_xlsx_bytes(
            [
                ["barcode", "name", "price_crc", "cost_crc"],
                [7441003000011, "Coca-Cola 600ml", 1100, 750],
                [7441003000022, "Galletas Chiky", 500, None],
            ],
            use_shared_strings=True,
            sheet_filename="catalogo.xml",
        )
        xlsx_path = Path(self._tmp.name) / "catalogo.xlsx"
        xlsx_path.write_bytes(xlsx_shared)

        preview = self.importer.preview(xlsx_path)
        self.assertTrue(preview.can_apply)
        self.assertEqual(preview.create_count, 2)
        self.assertEqual(preview.creates[0].barcode, "7441003000011")
        self.assertEqual(preview.creates[0].price_crc, 1100)
        self.assertEqual(preview.creates[0].cost_crc, 750)
        self.assertEqual(preview.creates[1].cost_crc, 0)
        self.assertIsNone(preview.creates[1].image_url)

        self.importer.apply(xlsx_path)
        self.assertEqual(len(self.products.list_all()), 2)

        # Inline strings without sharedStrings.xml, plus image_url column ignored.
        xlsx_inline = build_xlsx_bytes(
            [
                ["barcode", "name", "price_crc", "image_url"],
                ["7441003000033", "Atún Sardimar", 1250, "https://ignored.example/x.png"],
            ],
            use_shared_strings=False,
        )
        result = self.importer.apply(xlsx_inline, filename="inline.xlsx")
        self.assertEqual(result.created_count, 1)
        atun = self.products.get_by_barcode("7441003000033")
        assert atun is not None
        self.assertIsNone(atun.image_url)

    def test_preview_reports_errors_and_blocks_apply_atomically(self) -> None:
        csv_bytes = (
            "barcode,name,price_crc,cost_crc\n"
            "7441004000011,Producto Válido,1000,700\n"
            "7441004000022,Precio Decimal,999.5,500\n"
            "7441004000033,Costo Negativo,800,-100\n"
            "7441004000011,Duplicado en archivo,1200,700\n"
            ",Sin código,500,\n"
        ).encode("utf-8")

        preview = self.importer.preview(csv_bytes, filename="errores.csv")
        self.assertFalse(preview.can_apply)
        self.assertEqual(preview.create_count, 1)
        self.assertEqual(preview.error_count, 4)

        error_rows = {err.row_number for err in preview.errors}
        self.assertEqual(error_rows, {3, 4, 5, 6})

        with self.assertRaises(ImportValidationError):
            self.importer.apply(csv_bytes, filename="errores.csv")

        # Zero rows must be persisted when apply() rejects preview errors.
        self.assertEqual(self.products.list_all(), [])

    def test_xlsx_rejects_decimal_and_boolean_crc(self) -> None:
        xlsx_bad = build_xlsx_bytes(
            [
                ["barcode", "name", "price_crc", "cost_crc"],
                ["7441005000011", "Malo Decimal", 1250.5, 800],
                ["7441005000022", "Malo Bool", True, None],
            ]
        )
        preview = self.importer.preview(xlsx_bad, filename="malos.xlsx")
        self.assertFalse(preview.can_apply)
        self.assertEqual(preview.error_count, 2)
        self.assertEqual([e.field for e in preview.errors], ["price_crc", "price_crc"])

    def test_missing_required_columns_and_bad_extensions_raise(self) -> None:
        with self.assertRaises(ImportFileError):
            self.importer.preview(b"barcode,name\n123,Sin precio\n", filename="a.csv")

        with self.assertRaises(ImportFileError):
            self.importer.preview(b"hola", filename="catalogo.txt")

        with self.assertRaises(ImportFileError):
            self.importer.preview(b"not-a-zip", filename="corrupto.xlsx")

        with self.assertRaises(ImportFileError):
            self.importer.preview(b"", filename="vacio.csv")

        with self.assertRaises(ImportFileError):
            self.importer.preview(
                b"barcode,barcode,name,price_crc\n1,1,Test,100\n", filename="dup.csv"
            )

    def test_apply_rolls_back_all_changes_if_db_write_fails_mid_transaction(self) -> None:
        csv_bytes = (
            "barcode,name,price_crc,cost_crc\n"
            "7441006000011,Primero,1000,600\n"
            "7441006000022,Segundo,1500,900\n"
        ).encode("utf-8")

        original_create = ProductRepository.create
        calls = {"count": 0}

        def failing_create(self_repo: ProductRepository, **kwargs):
            calls["count"] += 1
            if calls["count"] == 2:
                raise RuntimeError("fallo simulado en mitad de transacción")
            return original_create(self_repo, **kwargs)

        with patch.object(ProductRepository, "create", failing_create):
            with self.assertRaises(RuntimeError):
                self.importer.apply(csv_bytes, filename="rollback.csv")

        # First product MUST have been rolled back.
        self.assertEqual(self.products.list_all(), [])


if __name__ == "__main__":
    unittest.main()
