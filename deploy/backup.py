"""Create a consistent SQLite WAL snapshot and archive it with product media."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import sqlite3
import tarfile
import tempfile


def _required_path(variable: str) -> Path:
    raw_value = os.environ.get(variable)
    if not raw_value:
        raise RuntimeError(f"Falta configurar la variable {variable}")
    return Path(raw_value).resolve()


def _backup_database(source_path: Path, destination_path: Path) -> None:
    if not source_path.is_file():
        raise FileNotFoundError(f"No existe la base de datos: {source_path}")
    with closing(sqlite3.connect(str(source_path), timeout=30)) as source:
        with closing(sqlite3.connect(str(destination_path), timeout=30)) as destination:
            source.backup(destination)
            result = destination.execute("PRAGMA integrity_check").fetchone()
            if result is None or result[0] != "ok":
                raise RuntimeError(f"El respaldo SQLite no pasó integrity_check: {result}")


def _prune_old_backups(backup_dir: Path, retention_days: int, now: datetime) -> None:
    cutoff = now - timedelta(days=retention_days)
    for archive in backup_dir.glob("lapultica-backup-*.tar.gz"):
        modified = datetime.fromtimestamp(archive.stat().st_mtime, timezone.utc)
        if modified < cutoff:
            archive.unlink()


def create_backup() -> Path:
    database_path = _required_path("POS_DB_PATH")
    media_dir = _required_path("POS_MEDIA_DIR")
    backup_dir = _required_path("POS_BACKUP_DIR")
    retention_days = int(os.environ.get("POS_BACKUP_RETENTION_DAYS", "14"))
    if retention_days < 1:
        raise ValueError("POS_BACKUP_RETENTION_DAYS debe ser mayor que cero")
    if not media_dir.is_dir():
        raise FileNotFoundError(f"No existe el directorio de media: {media_dir}")

    now = datetime.now(timezone.utc)
    timestamp = now.strftime("%Y%m%dT%H%M%SZ")
    archive_path = backup_dir / f"lapultica-backup-{timestamp}.tar.gz"
    backup_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".lapultica-backup-", dir=backup_dir) as temp:
        staging = Path(temp)
        snapshot_path = staging / "pos.db"
        _backup_database(database_path, snapshot_path)
        shutil.copytree(media_dir, staging / "media", symlinks=True)

        temporary_archive = staging / "backup.tar.gz"
        with tarfile.open(temporary_archive, mode="w:gz") as archive:
            archive.add(snapshot_path, arcname="pos.db")
            archive.add(staging / "media", arcname="media", recursive=True)

        os.replace(temporary_archive, archive_path)

    _prune_old_backups(backup_dir, retention_days, now)
    return archive_path


if __name__ == "__main__":
    print(create_backup())
