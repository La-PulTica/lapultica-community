"""Contracts and registry for La PulTica optional plugins."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import sqlite3
from typing import Any

from app.core import EventBus


class PluginError(Exception):
    """Base exception for plugin loading and registration errors."""


class PluginLoadError(PluginError):
    """Raised when a plugin module cannot be imported or registered."""

    def __init__(self, plugin_name: str, reason: str) -> None:
        self.plugin_name = plugin_name
        self.reason = reason
        super().__init__(f"Error al cargar plugin '{plugin_name}': {reason}")


@dataclass(frozen=True)
class LoadedPlugin:
    """Metadata describing a loaded and registered plugin."""

    name: str
    module_name: str
    version: str = "0.1.0"
    description: str = ""
    services: tuple[str, ...] = ()
    router_count: int = 0


class PluginContext:
    """Capabilities passed to plugins without coupling core modules to plugins."""

    def __init__(
        self,
        *,
        conn: sqlite3.Connection,
        event_bus: EventBus,
        config: Mapping[str, Any] | None = None,
    ) -> None:
        self.conn = conn
        self.event_bus = event_bus
        self.config: Mapping[str, Any] = dict(config or {})
        self._services: dict[str, Any] = {}
        self._routers: list[Any] = []
        self._subscriptions: list[tuple[type[Any], Callable[[Any], Any]]] = []
        self._current_plugin_services: list[str] = []
        self._current_plugin_routers: int = 0

    def begin_plugin(self) -> None:
        self._current_plugin_services = []
        self._current_plugin_routers = 0

    def current_plugin_summary(self) -> tuple[tuple[str, ...], int]:
        return tuple(self._current_plugin_services), self._current_plugin_routers

    def register_service(self, name: str, service: Any) -> None:
        if not name or not name.strip():
            raise PluginError("El nombre del servicio del plugin no puede estar vacío")
        clean_name = name.strip()
        if clean_name in self._services:
            raise PluginError(f"El servicio '{clean_name}' ya fue registrado por otro plugin")
        self._services[clean_name] = service
        self._current_plugin_services.append(clean_name)

    def get_service(self, name: str) -> Any:
        return self._services.get(name)

    def subscribe(self, event_type: type[Any], handler: Callable[[Any], Any]) -> None:
        self.event_bus.subscribe(event_type, handler)
        self._subscriptions.append((event_type, handler))

    def add_router(self, router: Any) -> None:
        self._routers.append(router)
        self._current_plugin_routers += 1

    @property
    def services(self) -> dict[str, Any]:
        return dict(self._services)

    @property
    def routers(self) -> tuple[Any, ...]:
        return tuple(self._routers)

    @property
    def subscriptions(self) -> tuple[tuple[type[Any], Callable[[Any], Any]], ...]:
        return tuple(self._subscriptions)


@dataclass
class PluginRegistry:
    """Result container holding all loaded plugins, errors, services, and routers."""

    context: PluginContext
    loaded: dict[str, LoadedPlugin] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)
    skipped: tuple[str, ...] = ()

    def get_service(self, name: str) -> Any:
        return self.context.get_service(name)

    @property
    def routers(self) -> tuple[Any, ...]:
        return self.context.routers

    @property
    def loaded_names(self) -> tuple[str, ...]:
        return tuple(self.loaded.keys())
