"""Public API for La PulTica plugin loader."""

from .base import LoadedPlugin, PluginContext, PluginError, PluginLoadError, PluginRegistry
from .loader import (
    DEFAULT_PLUGINS_DIR,
    discover_plugins,
    get_plugin_manifest,
    load_plugin,
    load_plugins,
)

__all__ = [
    "DEFAULT_PLUGINS_DIR",
    "LoadedPlugin",
    "PluginContext",
    "PluginError",
    "PluginLoadError",
    "PluginRegistry",
    "discover_plugins",
    "get_plugin_manifest",
    "load_plugin",
    "load_plugins",
]
