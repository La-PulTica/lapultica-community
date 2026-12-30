"""Excel/CSV catalog importer plugin for La PulTica."""

from __future__ import annotations

from app.plugins.base import PluginContext

from .api import create_catalog_import_router
from .parser import ImportFileError, SUPPORTED_EXTENSIONS
from .service import (
    OPTIONAL_COLUMNS,
    REQUIRED_COLUMNS,
    CatalogImporter,
    ImportPreview,
    ImportResult,
    ImportRowError,
    ImportRowPreview,
    ImportValidationError,
)

PLUGIN_NAME = "excel_importer"
PLUGIN_VERSION = "1.0.0"
PLUGIN_DESCRIPTION = "Importador de catálogo .xlsx/.csv con vista previa y carga transaccional sin fotos"


def register(context: PluginContext) -> None:
    """Register the catalog importer service into the plugin context."""
    context.register_service(PLUGIN_NAME, CatalogImporter(context.conn))
    db_path = context.config.get("db_path")
    if db_path is not None:
        context.add_router(create_catalog_import_router(db_path))


__all__ = [
    "OPTIONAL_COLUMNS",
    "PLUGIN_DESCRIPTION",
    "PLUGIN_NAME",
    "PLUGIN_VERSION",
    "REQUIRED_COLUMNS",
    "SUPPORTED_EXTENSIONS",
    "CatalogImporter",
    "ImportFileError",
    "ImportPreview",
    "ImportResult",
    "ImportRowError",
    "ImportRowPreview",
    "ImportValidationError",
    "register",
]
