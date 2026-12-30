"""HTTP endpoints for previewing and applying catalog imports."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile, status

from app.core import connect

from .parser import ImportFileError
from .service import CatalogImporter, ImportValidationError


def create_catalog_import_router(db_path: str | Path) -> APIRouter:
    router = APIRouter(prefix="/api/catalog/import", tags=["catalog import"])

    def process_file(file: UploadFile, *, apply: bool) -> dict[str, Any]:
        conn = connect(db_path)
        try:
            contents = file.file.read()
            importer = CatalogImporter(conn)
            if apply:
                return importer.apply(contents, filename=file.filename).to_dict()
            return importer.preview(contents, filename=file.filename).to_dict()
        except ImportFileError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        except ImportValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"message": str(exc), "preview": exc.preview.to_dict()},
            ) from exc
        finally:
            conn.close()

    @router.post("/preview", status_code=status.HTTP_200_OK)
    def preview_catalog(file: UploadFile = File(...)) -> dict[str, Any]:
        return process_file(file, apply=False)

    @router.post("/apply", status_code=status.HTTP_200_OK)
    def apply_catalog(file: UploadFile = File(...)) -> dict[str, Any]:
        return process_file(file, apply=True)

    return router
