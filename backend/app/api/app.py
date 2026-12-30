"""FastAPI application factory wiring core, media storage, routers, and optional plugins."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path
import sqlite3

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.core import DEFAULT_DB_PATH, EventBus, connect, init_db
from app.plugins import (
    PluginContext,
    PluginLoadError,
    PluginRegistry,
    load_plugins,
)

from .customers import create_customers_router
from .products import create_products_router
from .sales import create_payment_methods_router, create_sales_router
from .storage import MediaStorage


def create_app(
    *,
    db_path: str | Path | None = None,
    media_storage: MediaStorage | None = None,
    enabled_plugins: Sequence[str] | None = None,
    plugins_dir: str | Path | None = None,
    strict: bool = False,
) -> FastAPI:
    """Build a FastAPI app with PUT /api/products/{id}/image and decoupled plugin loading."""
    target_db = DEFAULT_DB_PATH if db_path is None else db_path
    init_db(target_db)

    storage = media_storage or MediaStorage.from_env()
    storage.media_dir.mkdir(parents=True, exist_ok=True)

    def _get_conn() -> Iterator[sqlite3.Connection]:
        conn = connect(target_db)
        try:
            yield conn
        finally:
            conn.close()

    def _get_storage() -> MediaStorage:
        return storage

    app = FastAPI(title="La PulTica POS API")
    event_bus = EventBus()

    def _get_event_bus() -> EventBus:
        return event_bus

    plugin_conn = connect(target_db)
    plugin_context = PluginContext(
        conn=plugin_conn,
        event_bus=event_bus,
        config={"db_path": str(target_db), "media_dir": str(storage.media_dir)},
    )
    try:
        registry: PluginRegistry = load_plugins(
            plugin_context,
            enabled_plugins=enabled_plugins,
            plugins_dir=plugins_dir,
            strict=strict,
        )
    except PluginLoadError:
        plugin_conn.close()
        raise

    app.state.db_path = target_db
    app.state.media_storage = storage
    app.state.event_bus = event_bus
    app.state.plugin_registry = registry
    app.state.plugin_conn = plugin_conn

    @app.on_event("shutdown")
    async def close_plugin_connection() -> None:
        plugin_conn.close()

    app.include_router(
        create_customers_router(get_conn=_get_conn, get_event_bus=_get_event_bus)
    )
    app.include_router(
        create_products_router(get_conn=_get_conn, get_storage=_get_storage)
    )
    app.include_router(create_payment_methods_router(get_conn=_get_conn))
    app.include_router(
        create_sales_router(get_conn=_get_conn, get_event_bus=_get_event_bus)
    )
    for plugin_router in registry.routers:
        app.include_router(plugin_router)

    app.mount(
        storage.url_prefix,
        StaticFiles(directory=str(storage.media_dir)),
        name="media",
    )

    return app
