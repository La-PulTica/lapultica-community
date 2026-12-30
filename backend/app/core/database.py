"""SQLite WAL connection management, schema migrations, and payment method seed."""

from __future__ import annotations

import os
from pathlib import Path
import sqlite3

DEFAULT_DB_PATH: Path = Path(
    os.environ.get("POS_DB_PATH", Path(__file__).resolve().parents[2] / "pos.db")
)

SCHEMA_VERSION = 3

# (code, label, requires_customer, enabled)
PAYMENT_METHODS_SEED: tuple[tuple[str, str, int, int], ...] = (
    ("cash", "Efectivo", 0, 1),
    ("sinpe", "SINPE Móvil", 0, 1),
    ("credit", "Fiado", 1, 1),
    ("card", "Tarjeta", 0, 0),
)

_MIGRATION_V1_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        barcode TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        price_crc INTEGER NOT NULL CHECK (typeof(price_crc) = 'integer' AND price_crc >= 0),
        cost_crc INTEGER CHECK (cost_crc IS NULL OR (typeof(cost_crc) = 'integer' AND cost_crc >= 0)),
        image_url TEXT,
        active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS payment_methods (
        code TEXT PRIMARY KEY,
        label TEXT NOT NULL,
        requires_customer INTEGER NOT NULL CHECK (requires_customer IN (0, 1)),
        enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS customers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        phone TEXT NOT NULL,
        credit_limit_crc INTEGER NOT NULL CHECK (typeof(credit_limit_crc) = 'integer' AND credit_limit_crc >= 0),
        balance_crc INTEGER NOT NULL DEFAULT 0 CHECK (typeof(balance_crc) = 'integer' AND balance_crc >= 0)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sales (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        subtotal_crc INTEGER NOT NULL CHECK (typeof(subtotal_crc) = 'integer' AND subtotal_crc >= 0),
        total_crc INTEGER NOT NULL CHECK (typeof(total_crc) = 'integer' AND total_crc >= 0),
        customer_id INTEGER REFERENCES customers(id),
        status TEXT NOT NULL DEFAULT 'completed'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sale_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sale_id INTEGER NOT NULL REFERENCES sales(id),
        payment_method_code TEXT NOT NULL REFERENCES payment_methods(code),
        amount_crc INTEGER NOT NULL CHECK (typeof(amount_crc) = 'integer' AND amount_crc > 0),
        reference TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS credit_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        customer_id INTEGER NOT NULL REFERENCES customers(id),
        sale_id INTEGER REFERENCES sales(id),
        entry_type TEXT NOT NULL CHECK (entry_type IN ('charge', 'payment')),
        payment_method_code TEXT REFERENCES payment_methods(code),
        amount_crc INTEGER NOT NULL CHECK (typeof(amount_crc) = 'integer' AND amount_crc > 0),
        created_at TEXT NOT NULL,
        CHECK (
            entry_type = 'charge'
            OR (
                entry_type = 'payment'
                AND payment_method_code IS NOT NULL
                AND payment_method_code IN ('cash', 'sinpe')
            )
        )
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_sales_created_at ON sales(created_at)",
    "CREATE INDEX IF NOT EXISTS idx_sales_customer_id ON sales(customer_id)",
    "CREATE INDEX IF NOT EXISTS idx_sale_payments_sale_id ON sale_payments(sale_id)",
    "CREATE INDEX IF NOT EXISTS idx_credit_ledger_customer_id ON credit_ledger(customer_id)",
    "CREATE INDEX IF NOT EXISTS idx_credit_ledger_sale_id ON credit_ledger(sale_id)",
)

_MIGRATION_V2_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE customers ADD COLUMN notes TEXT NOT NULL DEFAULT ''",
    """
    ALTER TABLE customers
    ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
    """,
    "ALTER TABLE customers ADD COLUMN created_at TEXT NOT NULL DEFAULT ''",
    """
    UPDATE customers
    SET created_at = strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
    WHERE created_at = ''
    """,
    """
    CREATE TABLE sale_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
        barcode TEXT NOT NULL,
        name TEXT NOT NULL,
        qty INTEGER NOT NULL CHECK (typeof(qty) = 'integer' AND qty > 0),
        unit_price_crc INTEGER NOT NULL
            CHECK (typeof(unit_price_crc) = 'integer' AND unit_price_crc >= 0)
    )
    """,
    "CREATE INDEX idx_sale_items_sale_id ON sale_items(sale_id, id)",
)

_MIGRATION_V3_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE products_v3 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        barcode TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        price_crc INTEGER NOT NULL
            CHECK (typeof(price_crc) = 'integer' AND price_crc > 0),
        cost_crc INTEGER NOT NULL DEFAULT 0
            CHECK (typeof(cost_crc) = 'integer' AND cost_crc >= 0),
        stock_qty INTEGER NOT NULL DEFAULT 0
            CHECK (typeof(stock_qty) = 'integer' AND stock_qty >= 0),
        is_favorite INTEGER NOT NULL DEFAULT 0
            CHECK (typeof(is_favorite) = 'integer' AND is_favorite IN (0, 1)),
        favorite_order INTEGER
            CHECK (favorite_order IS NULL OR
                   (typeof(favorite_order) = 'integer' AND favorite_order >= 0)),
        image_url TEXT,
        active INTEGER NOT NULL DEFAULT 1
            CHECK (typeof(active) = 'integer' AND active IN (0, 1)),
        updated_at TEXT NOT NULL
    )
    """,
    """
    INSERT INTO products_v3 (
        id, barcode, name, price_crc, cost_crc, stock_qty,
        is_favorite, favorite_order, image_url, active, updated_at
    )
    SELECT
        id, barcode, name, price_crc, COALESCE(cost_crc, 0), 0,
        0, NULL, image_url, active, updated_at
    FROM products
    """,
    "DROP TABLE products",
    "ALTER TABLE products_v3 RENAME TO products",
)

MIGRATIONS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (1, _MIGRATION_V1_STATEMENTS),
    (2, _MIGRATION_V2_STATEMENTS),
    (3, _MIGRATION_V3_STATEMENTS),
)


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection configured for WAL mode and strict foreign keys."""
    target = DEFAULT_DB_PATH if db_path is None else db_path
    if isinstance(target, Path) or (isinstance(target, str) and target != ":memory:"):
        path_obj = Path(target)
        path_obj.parent.mkdir(parents=True, exist_ok=True)
        conn_target = str(path_obj)
    else:
        conn_target = target

    conn = sqlite3.connect(conn_target, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def get_schema_version(conn: sqlite3.Connection) -> int:
    """Read the current schema version stored in SQLite's built-in user_version pragma."""
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0]) if row is not None else 0


def get_journal_mode(conn: sqlite3.Connection) -> str:
    """Return the active SQLite journal mode in lowercase."""
    row = conn.execute("PRAGMA journal_mode").fetchone()
    return str(row[0]).lower() if row is not None else ""


def apply_migrations(conn: sqlite3.Connection) -> int:
    """Apply pending schema migrations atomically without creating extra metadata tables."""
    current_version = get_schema_version(conn)
    for version, statements in MIGRATIONS:
        if version <= current_version:
            continue
        if version == 3:
            invalid_rows = conn.execute(
                "SELECT id, barcode FROM products WHERE price_crc <= 0 ORDER BY id"
            ).fetchall()
            if invalid_rows:
                products = ", ".join(
                    f"#{int(row['id'])} ({row['barcode']})" for row in invalid_rows
                )
                raise RuntimeError(
                    "No se puede migrar el catálogo v2.1: corrija primero los "
                    f"productos con price_crc <= 0: {products}"
                )
        with conn:
            for statement in statements:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {version}")
        current_version = version
    return current_version


def seed_payment_methods(conn: sqlite3.Connection) -> None:
    """Restore default v1 payment methods idempotently."""
    with conn:
        conn.executemany(
            """
            INSERT INTO payment_methods (code, label, requires_customer, enabled)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(code) DO UPDATE SET
                label = excluded.label,
                requires_customer = excluded.requires_customer,
                enabled = excluded.enabled
            """,
            PAYMENT_METHODS_SEED,
        )


def init_db(db_path: str | Path | None = None) -> str:
    """Create or migrate the SQLite WAL database and seed default payment methods."""
    conn = connect(db_path)
    try:
        apply_migrations(conn)
        seed_payment_methods(conn)
        if db_path is None:
            return str(DEFAULT_DB_PATH)
        return str(db_path)
    finally:
        conn.close()
