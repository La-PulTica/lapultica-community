"""Dynamic loader for optional modules inside backend/app/plugins/."""

from __future__ import annotations

from collections.abc import Sequence
import importlib
import importlib.util
from pathlib import Path
import sys
from types import ModuleType
from typing import Any

from .base import LoadedPlugin, PluginContext, PluginLoadError, PluginRegistry

DEFAULT_PLUGINS_DIR: Path = Path(__file__).resolve().parent
_INFRASTRUCTURE_MODULES: frozenset[str] = frozenset({"base", "loader"})


def discover_plugins(plugins_dir: str | Path | None = None) -> list[str]:
    """Discover candidate plugin names (packages or .py modules) in plugins_dir."""
    directory = DEFAULT_PLUGINS_DIR if plugins_dir is None else Path(plugins_dir)
    if not directory.is_dir():
        return []

    names: set[str] = set()
    for entry in directory.iterdir():
        if entry.name.startswith("_"):
            continue
        if entry.is_dir() and (entry / "__init__.py").is_file():
            names.add(entry.name)
        elif entry.is_file() and entry.suffix == ".py":
            stem = entry.stem
            if stem not in _INFRASTRUCTURE_MODULES:
                names.add(stem)
    return sorted(names)


def _import_plugin_module(
    plugin_name: str,
    *,
    plugins_dir: Path,
    package_prefix: str = "app.plugins",
) -> ModuleType:
    """Import a plugin either via package import (default) or file location (custom dir)."""
    if plugins_dir.resolve() == DEFAULT_PLUGINS_DIR.resolve():
        module_name = f"{package_prefix}.{plugin_name}"
        return importlib.import_module(module_name)

    pkg_init = plugins_dir / plugin_name / "__init__.py"
    mod_file = plugins_dir / f"{plugin_name}.py"
    if pkg_init.is_file():
        target = pkg_init
        submodule_locations = [str(pkg_init.parent)]
    elif mod_file.is_file():
        target = mod_file
        submodule_locations = None
    else:
        raise PluginLoadError(
            plugin_name, f"No se encontró el módulo en {plugins_dir}"
        )

    module_name = f"_lapultica_dynamic_plugin_{abs(hash(str(plugins_dir.resolve())))}_{plugin_name}"
    spec = importlib.util.spec_from_file_location(
        module_name,
        target,
        submodule_search_locations=submodule_locations,
    )
    if spec is None or spec.loader is None:
        raise PluginLoadError(plugin_name, f"No se pudo crear el spec de importación para {target}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return module


def load_plugin(
    plugin_name: str,
    context: PluginContext,
    *,
    plugins_dir: str | Path | None = None,
    package_prefix: str = "app.plugins",
) -> LoadedPlugin:
    """Import and register a single plugin into the provided PluginContext."""
    directory = DEFAULT_PLUGINS_DIR if plugins_dir is None else Path(plugins_dir)
    if not plugin_name or plugin_name.startswith("_") or plugin_name in _INFRASTRUCTURE_MODULES:
        raise PluginLoadError(plugin_name, "Nombre de plugin inválido")

    try:
        module = _import_plugin_module(
            plugin_name, plugins_dir=directory, package_prefix=package_prefix
        )
    except PluginLoadError:
        raise
    except Exception as exc:
        raise PluginLoadError(plugin_name, f"Fallo al importar: {exc}") from exc

    register_fn = getattr(module, "register", None)
    if not callable(register_fn):
        raise PluginLoadError(
            plugin_name, "El plugin debe exponer una función callable 'register(context)'"
        )

    context.begin_plugin()
    try:
        register_fn(context)
    except Exception as exc:
        raise PluginLoadError(plugin_name, f"Fallo durante register(context): {exc}") from exc

    services, router_count = context.current_plugin_summary()
    resolved_name = str(getattr(module, "PLUGIN_NAME", plugin_name))
    version = str(getattr(module, "PLUGIN_VERSION", "0.1.0"))
    description = str(getattr(module, "PLUGIN_DESCRIPTION", ""))

    return LoadedPlugin(
        name=resolved_name,
        module_name=module.__name__,
        version=version,
        description=description,
        services=services,
        router_count=router_count,
    )


def load_plugins(
    context: PluginContext,
    *,
    enabled_plugins: Sequence[str] | None = None,
    plugins_dir: str | Path | None = None,
    strict: bool = False,
    package_prefix: str = "app.plugins",
) -> PluginRegistry:
    """Discover and load optional plugins, isolating core from plugin presence."""
    directory = DEFAULT_PLUGINS_DIR if plugins_dir is None else Path(plugins_dir)
    discovered = discover_plugins(directory)

    if enabled_plugins is None:
        targets = discovered
        skipped: list[str] = []
    else:
        enabled_set = list(dict.fromkeys(name.strip() for name in enabled_plugins if name.strip()))
        targets = enabled_set
        skipped = [name for name in discovered if name not in enabled_set]

    loaded: dict[str, LoadedPlugin] = {}
    failed: dict[str, str] = {}

    for name in targets:
        try:
            plugin = load_plugin(
                name,
                context,
                plugins_dir=directory,
                package_prefix=package_prefix,
            )
            loaded[plugin.name] = plugin
        except PluginLoadError as exc:
            if strict:
                raise
            failed[name] = exc.reason

    return PluginRegistry(
        context=context,
        loaded=loaded,
        failed=failed,
        skipped=tuple(skipped),
    )


def get_plugin_manifest(plugin: LoadedPlugin) -> dict[str, Any]:
    """Return a JSON-serializable summary of a loaded plugin."""
    return {
        "name": plugin.name,
        "module_name": plugin.module_name,
        "version": plugin.version,
        "description": plugin.description,
        "services": list(plugin.services),
        "router_count": plugin.router_count,
    }
