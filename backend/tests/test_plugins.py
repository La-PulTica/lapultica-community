"""Unit tests for La PulTica Phase 2 plugin loader and decoupling."""

from __future__ import annotations

import ast
from pathlib import Path
import tempfile
import unittest

from app.core import EventBus, SaleCompleted, connect, init_db
from app.plugins import (
    PluginContext,
    PluginLoadError,
    discover_plugins,
    get_plugin_manifest,
    load_plugins,
)
from app.plugins.excel_importer import CatalogImporter


class Phase2PluginLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "pos.db"
        init_db(self.db_path)
        self.conn = connect(self.db_path)
        self.bus = EventBus()

    def tearDown(self) -> None:
        self.conn.close()
        self._tmp.cleanup()

    def test_core_does_not_import_plugins_or_api(self) -> None:
        core_dir = Path(__file__).resolve().parents[1] / "app" / "core"
        for py_file in core_dir.glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(
                            alias.name.startswith(("app.plugins", "app.api")),
                            f"{py_file.name} imports forbidden module {alias.name}",
                        )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertFalse(
                        node.module.startswith(("app.plugins", "app.api")),
                        f"{py_file.name} imports from forbidden module {node.module}",
                    )

    def test_discovers_and_loads_excel_importer_plugin(self) -> None:
        discovered = discover_plugins()
        self.assertIn("excel_importer", discovered)
        self.assertNotIn("base", discovered)
        self.assertNotIn("loader", discovered)

        context = PluginContext(conn=self.conn, event_bus=self.bus)
        registry = load_plugins(context, enabled_plugins=["excel_importer"])

        self.assertEqual(registry.loaded_names, ("excel_importer",))
        self.assertEqual(registry.failed, {})
        importer = registry.get_service("excel_importer")
        self.assertIsInstance(importer, CatalogImporter)

        manifest = get_plugin_manifest(registry.loaded["excel_importer"])
        self.assertEqual(manifest["name"], "excel_importer")
        self.assertEqual(manifest["services"], ["excel_importer"])

    def test_allowlist_empty_loads_nothing_without_breaking_core(self) -> None:
        context = PluginContext(conn=self.conn, event_bus=self.bus)
        registry = load_plugins(context, enabled_plugins=[])
        self.assertEqual(registry.loaded_names, ())
        self.assertIn("excel_importer", registry.skipped)
        self.assertIsNone(registry.get_service("excel_importer"))

    def test_missing_plugin_is_isolated_by_default_and_explicit_strict_raises(self) -> None:
        from app.api.app import create_app
        from app.api.storage import MediaStorage

        media_dir = Path(self._tmp.name) / "media"
        storage = MediaStorage(media_dir=media_dir)

        app = create_app(
            db_path=self.db_path,
            media_storage=storage,
            enabled_plugins=["missing_optional"],
        )
        registry = app.state.plugin_registry
        self.assertEqual(registry.loaded_names, ())
        self.assertIn("missing_optional", registry.failed)
        app.state.plugin_conn.close()

        with self.assertRaises(PluginLoadError):
            create_app(
                db_path=self.db_path,
                media_storage=storage,
                enabled_plugins=["missing_optional"],
                strict=True,
            )

    def test_custom_plugins_dir_subscription_router_and_error_isolation(self) -> None:
        plugins_dir = Path(self._tmp.name) / "custom_plugins"
        plugins_dir.mkdir()

        # Valid single-file plugin subscribing to SaleCompleted and registering a router/service.
        (plugins_dir / "ticket_notifier.py").write_text(
            """
from app.core import SaleCompleted

PLUGIN_NAME = "ticket_notifier"
PLUGIN_VERSION = "0.2.0"
PLUGIN_DESCRIPTION = "Demo plugin"

def register(context):
    events = []
    context.subscribe(SaleCompleted, events.append)
    context.register_service("ticket_events", events)
    context.add_router({"fake_router": True})
""",
            encoding="utf-8",
        )
        # Valid package plugin.
        pkg_dir = plugins_dir / "pkg_demo"
        pkg_dir.mkdir()
        (pkg_dir / "__init__.py").write_text(
            """
PLUGIN_NAME = "pkg_demo"
def register(context):
    context.register_service("pkg_ready", True)
""",
            encoding="utf-8",
        )
        # Invalid plugin missing register().
        (plugins_dir / "broken_no_register.py").write_text(
            "VALUE = 123\n", encoding="utf-8"
        )
        # Invalid plugin raising inside register().
        (plugins_dir / "broken_raises.py").write_text(
            """
def register(context):
    raise RuntimeError("boom")
""",
            encoding="utf-8",
        )
        # Ignored private module.
        (plugins_dir / "_ignored.py").write_text("VALUE = 0\n", encoding="utf-8")

        self.assertEqual(
            discover_plugins(plugins_dir),
            ["broken_no_register", "broken_raises", "pkg_demo", "ticket_notifier"],
        )

        # The default strict=False isolates failures and loads healthy plugins.
        context = PluginContext(conn=self.conn, event_bus=self.bus)
        registry = load_plugins(context, plugins_dir=plugins_dir)
        self.assertEqual(set(registry.loaded_names), {"ticket_notifier", "pkg_demo"})
        self.assertEqual(
            set(registry.failed.keys()), {"broken_no_register", "broken_raises"}
        )
        self.assertTrue(registry.get_service("pkg_ready"))
        self.assertEqual(len(registry.routers), 1)

        sample_event = SaleCompleted(
            sale_id=1,
            subtotal_crc=500,
            total_crc=500,
            customer_id=None,
            status="completed",
            payments=(),
            created_at="2026-12-22T00:00:00+00:00",
        )
        self.bus.publish(sample_event)
        self.assertEqual(registry.get_service("ticket_events"), [sample_event])

        # strict=True raises PluginLoadError on broken plugins.
        strict_ctx = PluginContext(conn=self.conn, event_bus=EventBus())
        with self.assertRaises(PluginLoadError):
            load_plugins(
                strict_ctx,
                enabled_plugins=["broken_no_register"],
                plugins_dir=plugins_dir,
                strict=True,
            )


if __name__ == "__main__":
    unittest.main()
