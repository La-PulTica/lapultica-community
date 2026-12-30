"""Preview and transactional import service for .xlsx/.csv product catalogs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
from typing import Any

from app.core import ProductRepository, utc_now_iso

from .parser import ImportFileError, parse_catalog_source

REQUIRED_COLUMNS: tuple[str, ...] = ("barcode", "name", "price_crc")
OPTIONAL_COLUMNS: tuple[str, ...] = ("cost_crc",)
KNOWN_COLUMNS: tuple[str, ...] = REQUIRED_COLUMNS + OPTIONAL_COLUMNS

_INT_RE = re.compile(r"^\d+$")


@dataclass(frozen=True)
class ImportRowPreview:
    """Single valid row classified as create, update, or unchanged."""

    row_number: int
    action: str  # "create" | "update" | "unchanged"
    barcode: str
    name: str
    price_crc: int
    cost_crc: int | None
    image_url: str | None
    existing_product_id: int | None = None
    previous_name: str | None = None
    previous_price_crc: int | None = None
    previous_cost_crc: int | None = None


@dataclass(frozen=True)
class ImportRowError:
    """Validation error detected on a specific row during preview."""

    row_number: int
    field: str
    message: str
    raw_value: str | None = None


@dataclass(frozen=True)
class ImportPreview:
    """Dry-run summary before applying changes in a SQLite transaction."""

    creates: tuple[ImportRowPreview, ...]
    updates: tuple[ImportRowPreview, ...]
    unchanged: tuple[ImportRowPreview, ...]
    errors: tuple[ImportRowError, ...]
    has_cost_column: bool
    total_rows: int

    @property
    def create_count(self) -> int:
        return len(self.creates)

    @property
    def update_count(self) -> int:
        return len(self.updates)

    @property
    def unchanged_count(self) -> int:
        return len(self.unchanged)

    @property
    def error_count(self) -> int:
        return len(self.errors)

    @property
    def can_apply(self) -> bool:
        return self.error_count == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": {
                "total_rows": self.total_rows,
                "create_count": self.create_count,
                "update_count": self.update_count,
                "unchanged_count": self.unchanged_count,
                "error_count": self.error_count,
                "has_cost_column": self.has_cost_column,
                "can_apply": self.can_apply,
            },
            "creates": [vars(item) for item in self.creates],
            "updates": [vars(item) for item in self.updates],
            "unchanged": [vars(item) for item in self.unchanged],
            "errors": [vars(item) for item in self.errors],
        }


@dataclass(frozen=True)
class ImportResult:
    """Outcome of a committed transactional import."""

    created_count: int
    updated_count: int
    unchanged_count: int
    error_count: int
    created_ids: tuple[int, ...]
    updated_ids: tuple[int, ...]
    errors: tuple[ImportRowError, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "created_count": self.created_count,
            "updated_count": self.updated_count,
            "unchanged_count": self.unchanged_count,
            "error_count": self.error_count,
            "created_ids": list(self.created_ids),
            "updated_ids": list(self.updated_ids),
            "errors": [vars(item) for item in self.errors],
        }


class ImportValidationError(ValueError):
    """Raised when apply() is called on a file containing preview errors."""

    def __init__(self, preview: ImportPreview) -> None:
        self.preview = preview
        super().__init__(
            f"La importación tiene {preview.error_count} error(es) y no se aplicó ningún cambio"
        )


def _parse_crc_cell(
    raw: str,
    *,
    field: str,
    row_number: int,
    required: bool,
) -> tuple[int | None, ImportRowError | None]:
    cleaned = raw.strip()
    if cleaned == "":
        if required:
            return None, ImportRowError(
                row_number=row_number,
                field=field,
                message=f"{field} es obligatorio",
                raw_value=raw,
            )
        return None, None

    if not _INT_RE.fullmatch(cleaned):
        return None, ImportRowError(
            row_number=row_number,
            field=field,
            message=f"{field} debe ser un entero no negativo en colones (CRC), sin decimales",
            raw_value=raw,
        )
    return int(cleaned), None


def _map_headers(header_cells: list[str]) -> dict[str, int]:
    col_map: dict[str, int] = {}
    for idx, raw_name in enumerate(header_cells):
        normalized = raw_name.strip().lower()
        if not normalized:
            continue
        if normalized in KNOWN_COLUMNS:
            if normalized in col_map:
                raise ImportFileError(f"Columna duplicada en el encabezado: '{normalized}'")
            col_map[normalized] = idx

    missing = [col for col in REQUIRED_COLUMNS if col not in col_map]
    if missing:
        raise ImportFileError(
            f"Faltan columnas obligatorias: {', '.join(missing)}"
        )
    return col_map


def _cell_at(cells: list[str], index: int | None) -> str:
    if index is None or index >= len(cells):
        return ""
    return cells[index]


class CatalogImporter:
    """Imports product catalogs from .xlsx or .csv without requiring photos."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._products = ProductRepository(conn)

    def preview(
        self,
        source: bytes | str | Path,
        *,
        filename: str | None = None,
    ) -> ImportPreview:
        """Analyze a .xlsx or .csv catalog without writing to SQLite."""
        rows = parse_catalog_source(source, filename=filename)
        if not rows:
            raise ImportFileError("El archivo está vacío o no contiene encabezados")

        _, header_cells = rows[0]
        col_map = _map_headers(header_cells)
        has_cost_column = "cost_crc" in col_map
        data_rows = rows[1:]

        creates: list[ImportRowPreview] = []
        updates: list[ImportRowPreview] = []
        unchanged: list[ImportRowPreview] = []
        errors: list[ImportRowError] = []
        seen_barcodes: dict[str, int] = {}

        for row_number, cells in data_rows:
            row_errors: list[ImportRowError] = []

            barcode = _cell_at(cells, col_map["barcode"]).strip()
            name = _cell_at(cells, col_map["name"]).strip()
            raw_price = _cell_at(cells, col_map["price_crc"])
            raw_cost = _cell_at(cells, col_map.get("cost_crc"))

            if not barcode:
                row_errors.append(
                    ImportRowError(
                        row_number=row_number,
                        field="barcode",
                        message="barcode es obligatorio",
                        raw_value=barcode,
                    )
                )
            elif barcode in seen_barcodes:
                row_errors.append(
                    ImportRowError(
                        row_number=row_number,
                        field="barcode",
                        message=(
                            f"barcode '{barcode}' está duplicado dentro del archivo "
                            f"(primera aparición en fila {seen_barcodes[barcode]})"
                        ),
                        raw_value=barcode,
                    )
                )
            else:
                seen_barcodes[barcode] = row_number

            if not name:
                row_errors.append(
                    ImportRowError(
                        row_number=row_number,
                        field="name",
                        message="name es obligatorio",
                        raw_value=name,
                    )
                )

            price_crc, price_error = _parse_crc_cell(
                raw_price, field="price_crc", row_number=row_number, required=True
            )
            if price_error is not None:
                row_errors.append(price_error)
            elif price_crc == 0:
                row_errors.append(
                    ImportRowError(
                        row_number=row_number,
                        field="price_crc",
                        message="price_crc debe ser mayor que cero",
                        raw_value=raw_price,
                    )
                )

            cost_crc: int | None = 0
            if has_cost_column:
                cost_crc, cost_error = _parse_crc_cell(
                    raw_cost, field="cost_crc", row_number=row_number, required=False
                )
                if cost_error is not None:
                    row_errors.append(cost_error)
                elif cost_crc is None:
                    cost_crc = 0

            if row_errors:
                errors.extend(row_errors)
                continue

            assert price_crc is not None
            existing = self._products.get_by_barcode(barcode)
            if existing is None:
                creates.append(
                    ImportRowPreview(
                        row_number=row_number,
                        action="create",
                        barcode=barcode,
                        name=name,
                        price_crc=price_crc,
                        cost_crc=cost_crc,
                        image_url=None,
                    )
                )
                continue

            effective_cost = cost_crc if has_cost_column else existing.cost_crc
            has_changes = (
                existing.name != name
                or existing.price_crc != price_crc
                or (has_cost_column and existing.cost_crc != cost_crc)
            )
            item = ImportRowPreview(
                row_number=row_number,
                action="update" if has_changes else "unchanged",
                barcode=barcode,
                name=name,
                price_crc=price_crc,
                cost_crc=effective_cost,
                image_url=existing.image_url,
                existing_product_id=existing.id,
                previous_name=existing.name,
                previous_price_crc=existing.price_crc,
                previous_cost_crc=existing.cost_crc,
            )
            if has_changes:
                updates.append(item)
            else:
                unchanged.append(item)

        return ImportPreview(
            creates=tuple(creates),
            updates=tuple(updates),
            unchanged=tuple(unchanged),
            errors=tuple(errors),
            has_cost_column=has_cost_column,
            total_rows=len(data_rows),
        )

    def apply(
        self,
        source: bytes | str | Path,
        *,
        filename: str | None = None,
        allow_partial: bool = False,
        updated_at: str | None = None,
    ) -> ImportResult:
        """Apply a .xlsx or .csv import atomically inside a single SQLite transaction."""
        preview_result = self.preview(source, filename=filename)
        if preview_result.errors and not allow_partial:
            raise ImportValidationError(preview_result)

        timestamp = updated_at or utc_now_iso()
        created_ids: list[int] = []
        updated_ids: list[int] = []

        with self._conn:
            for item in preview_result.creates:
                created = self._products.create(
                    barcode=item.barcode,
                    name=item.name,
                    price_crc=item.price_crc,
                    cost_crc=item.cost_crc,
                    image_url=None,
                    active=True,
                    updated_at=timestamp,
                    commit=False,
                )
                created_ids.append(created.id)

            for item in preview_result.updates:
                assert item.existing_product_id is not None
                updated = self._products.update_catalog_entry(
                    item.existing_product_id,
                    name=item.name,
                    price_crc=item.price_crc,
                    cost_crc=item.cost_crc,
                    update_cost=preview_result.has_cost_column,
                    updated_at=timestamp,
                    commit=False,
                )
                updated_ids.append(updated.id)

        return ImportResult(
            created_count=len(created_ids),
            updated_count=len(updated_ids),
            unchanged_count=preview_result.unchanged_count,
            error_count=preview_result.error_count,
            created_ids=tuple(created_ids),
            updated_ids=tuple(updated_ids),
            errors=preview_result.errors,
        )
