"""Stdlib-only .csv and .xlsx (OOXML) table parser for catalog imports."""

from __future__ import annotations

import csv
import io
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import zipfile

SUPPORTED_EXTENSIONS: tuple[str, ...] = (".csv", ".xlsx")

_CELL_REF_RE = re.compile(r"^([A-Za-z]+)\d+$")
_NS_REL_ATTR = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


class ImportFileError(ValueError):
    """Raised when an import file cannot be read, decoded, or parsed."""


def _col_letters_to_index(letters: str) -> int:
    index = 0
    for ch in letters.upper():
        index = index * 26 + (ord(ch) - ord("A") + 1)
    return index - 1


def _is_empty_row(row: list[str]) -> bool:
    return all(cell.strip() == "" for cell in row)


def _detect_csv_delimiter(sample_line: str) -> str:
    comma_count = sample_line.count(",")
    semicolon_count = sample_line.count(";")
    if semicolon_count > comma_count:
        return ";"
    return ","


def parse_csv_bytes(data: bytes) -> list[tuple[int, list[str]]]:
    """Parse UTF-8/UTF-8-SIG CSV bytes into (1-based row_number, cells) tuples."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportFileError(
            "El archivo CSV debe estar codificado en UTF-8"
        ) from exc

    if not text.strip():
        return []

    first_non_empty = next(
        (line for line in text.splitlines() if line.strip()),
        "",
    )
    delimiter = _detect_csv_delimiter(first_non_empty)

    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    rows: list[tuple[int, list[str]]] = []
    for row_number, raw_row in enumerate(reader, start=1):
        cells = [cell.strip() for cell in raw_row]
        if _is_empty_row(cells):
            continue
        rows.append((row_number, cells))
    return rows


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _read_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    try:
        raw = zf.read("xl/sharedStrings.xml")
    except KeyError:
        return []

    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ImportFileError("sharedStrings.xml inválido en el archivo .xlsx") from exc

    strings: list[str] = []
    for si in root:
        if _local_name(si.tag) != "si":
            continue
        parts: list[str] = []
        for child in si:
            tag = _local_name(child.tag)
            if tag == "t":
                if child.text:
                    parts.append(child.text)
            elif tag == "r":
                for sub in child:
                    if _local_name(sub.tag) == "t" and sub.text:
                        parts.append(sub.text)
        strings.append("".join(parts))
    return strings


def _resolve_first_sheet_path(zf: zipfile.ZipFile) -> str:
    names = set(zf.namelist())
    if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
        try:
            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        except ET.ParseError as exc:
            raise ImportFileError("Metadatos inválidos en el archivo .xlsx") from exc

        rel_targets: dict[str, str] = {}
        for rel in rels_root:
            if _local_name(rel.tag) != "Relationship":
                continue
            rel_id = rel.attrib.get("Id")
            target = rel.attrib.get("Target")
            if rel_id and target:
                rel_targets[rel_id] = target

        for elem in wb_root.iter():
            if _local_name(elem.tag) == "sheet":
                rel_id = elem.attrib.get(f"{{{_NS_REL_ATTR}}}id")
                target = rel_targets.get(rel_id or "")
                if target:
                    normalized = target.lstrip("/")
                    if not normalized.startswith("xl/"):
                        normalized = f"xl/{normalized}"
                    if normalized in names:
                        return normalized
                break

    if "xl/worksheets/sheet1.xml" in names:
        return "xl/worksheets/sheet1.xml"

    worksheet_candidates = sorted(
        name for name in names if name.startswith("xl/worksheets/") and name.endswith(".xml")
    )
    if worksheet_candidates:
        return worksheet_candidates[0]

    raise ImportFileError("El archivo .xlsx no contiene hojas de cálculo")


def _extract_cell_text(cell: ET.Element, shared_strings: list[str]) -> str:
    cell_type = cell.attrib.get("t", "")

    if cell_type == "inlineStr":
        parts: list[str] = []
        for elem in cell.iter():
            if _local_name(elem.tag) == "t" and elem.text:
                parts.append(elem.text)
        return "".join(parts).strip()

    value_elem = next(
        (child for child in cell if _local_name(child.tag) == "v"),
        None,
    )
    if value_elem is None or value_elem.text is None:
        return ""

    raw_val = value_elem.text
    if cell_type == "s":
        try:
            return shared_strings[int(raw_val)].strip()
        except (ValueError, IndexError) as exc:
            raise ImportFileError(
                f"Índice de texto compartido inválido en .xlsx: {raw_val}"
            ) from exc
    if cell_type == "b":
        return "TRUE" if raw_val.strip() == "1" else "FALSE"
    return raw_val.strip()


def parse_xlsx_bytes(data: bytes) -> list[tuple[int, list[str]]]:
    """Parse the first worksheet of an .xlsx file into (1-based row_number, cells) tuples."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data), "r")
    except zipfile.BadZipFile as exc:
        raise ImportFileError("El archivo .xlsx está corrupto o no es un ZIP válido") from exc

    with zf:
        shared_strings = _read_shared_strings(zf)
        sheet_path = _resolve_first_sheet_path(zf)
        try:
            sheet_root = ET.fromstring(zf.read(sheet_path))
        except (KeyError, ET.ParseError) as exc:
            raise ImportFileError("No se pudo leer la hoja principal del archivo .xlsx") from exc

    rows: list[tuple[int, list[str]]] = []
    next_row_num = 1
    for elem in sheet_root.iter():
        if _local_name(elem.tag) != "row":
            continue
        raw_row_num = elem.attrib.get("r")
        try:
            row_number = int(raw_row_num) if raw_row_num else next_row_num
        except ValueError:
            row_number = next_row_num
        next_row_num = row_number + 1

        cell_map: dict[int, str] = {}
        fallback_col = 0
        for child in elem:
            if _local_name(child.tag) != "c":
                continue
            ref = child.attrib.get("r", "")
            match = _CELL_REF_RE.match(ref)
            if match:
                col_idx = _col_letters_to_index(match.group(1))
            else:
                col_idx = fallback_col
            fallback_col = col_idx + 1
            cell_map[col_idx] = _extract_cell_text(child, shared_strings)

        if not cell_map:
            continue
        max_col = max(cell_map.keys())
        cells = [cell_map.get(i, "") for i in range(max_col + 1)]
        if _is_empty_row(cells):
            continue
        rows.append((row_number, cells))
    return rows


def parse_catalog_source(
    source: bytes | str | Path,
    *,
    filename: str | None = None,
) -> list[tuple[int, list[str]]]:
    """Read raw catalog rows from a .csv or .xlsx file path or in-memory bytes."""
    if isinstance(source, (str, Path)):
        path = Path(source)
        if not path.is_file():
            raise ImportFileError(f"Archivo no encontrado: {path}")
        resolved_name = filename or path.name
        data = path.read_bytes()
    else:
        resolved_name = filename or ""
        data = source

    ext = Path(resolved_name).suffix.lower()
    if ext == ".csv":
        return parse_csv_bytes(data)
    if ext == ".xlsx":
        return parse_xlsx_bytes(data)
    raise ImportFileError(
        f"Formato no soportado '{ext or 'desconocido'}'. Use archivos .xlsx o .csv"
    )
