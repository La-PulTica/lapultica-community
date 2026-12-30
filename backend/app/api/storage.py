"""Configurable local media storage for product images."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3
import tempfile
import uuid

from app.core import NotFoundError, Product, ProductRepository

DEFAULT_MEDIA_DIR: Path = Path(__file__).resolve().parents[2] / "media"
DEFAULT_MEDIA_URL_PREFIX: str = "/media"
DEFAULT_MAX_IMAGE_BYTES: int = 5 * 1024 * 1024  # 5 MiB

# Canonical extension <-> MIME mapping validated by file magic bytes.
ALLOWED_IMAGE_FORMATS: dict[str, tuple[str, ...]] = {
    ".jpg": ("image/jpeg", "image/jpg"),
    ".png": ("image/png",),
    ".webp": ("image/webp",),
}
ALLOWED_CONTENT_TYPES: frozenset[str] = frozenset(
    mime for mimes in ALLOWED_IMAGE_FORMATS.values() for mime in mimes
)


class MediaStorageError(Exception):
    """Base exception for media storage operations."""


class ImageValidationError(MediaStorageError):
    """Raised when an uploaded file is empty, unsupported, or corrupt."""


class ImageTooLargeError(ImageValidationError):
    """Raised when an uploaded image exceeds the configured size limit."""


@dataclass(frozen=True)
class StoredImage:
    """Result of persisting a validated product image."""

    relative_path: str
    url: str
    size_bytes: int
    content_type: str


def _normalize_url_prefix(prefix: str) -> str:
    cleaned = prefix.strip()
    if not cleaned:
        return DEFAULT_MEDIA_URL_PREFIX
    if not cleaned.startswith("/"):
        cleaned = f"/{cleaned}"
    return cleaned.rstrip("/") or "/"


def detect_image_format(data: bytes) -> tuple[str, str] | None:
    """Inspect magic bytes and return (extension, canonical_mime) or None."""
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    return None


class MediaStorage:
    """Manages saving, replacing, and deleting product images under a configurable directory."""

    def __init__(
        self,
        media_dir: str | Path | None = None,
        *,
        url_prefix: str = DEFAULT_MEDIA_URL_PREFIX,
        max_bytes: int = DEFAULT_MAX_IMAGE_BYTES,
    ) -> None:
        if max_bytes <= 0:
            raise ValueError("max_bytes debe ser mayor que cero")
        self.media_dir: Path = (
            DEFAULT_MEDIA_DIR if media_dir is None else Path(media_dir)
        ).resolve()
        self.products_dir: Path = (self.media_dir / "products").resolve()
        self.url_prefix: str = _normalize_url_prefix(url_prefix)
        self.max_bytes: int = max_bytes

    @classmethod
    def from_env(cls) -> MediaStorage:
        """Build a MediaStorage instance from POS_MEDIA_* environment variables."""
        raw_dir = os.environ.get("POS_MEDIA_DIR")
        raw_prefix = os.environ.get("POS_MEDIA_URL_PREFIX", DEFAULT_MEDIA_URL_PREFIX)
        raw_max = os.environ.get("POS_MAX_IMAGE_BYTES")
        max_bytes = int(raw_max) if raw_max else DEFAULT_MAX_IMAGE_BYTES
        return cls(
            media_dir=Path(raw_dir) if raw_dir else DEFAULT_MEDIA_DIR,
            url_prefix=raw_prefix,
            max_bytes=max_bytes,
        )

    def validate_image(
        self,
        data: bytes,
        *,
        content_type: str | None = None,
        filename: str | None = None,
    ) -> tuple[str, str]:
        """Validate payload size, declared MIME/extension (if provided), and magic bytes."""
        if not data:
            raise ImageValidationError("El archivo de imagen está vacío")
        if len(data) > self.max_bytes:
            raise ImageTooLargeError(
                f"La imagen supera el tamaño máximo permitido ({self.max_bytes} bytes)"
            )

        detected = detect_image_format(data)
        if detected is None:
            raise ImageValidationError(
                "Formato de imagen no válido. Se permiten únicamente JPEG, PNG o WebP"
            )
        ext, canonical_mime = detected

        if content_type:
            normalized_ct = content_type.split(";", 1)[0].strip().lower()
            if normalized_ct and normalized_ct != "application/octet-stream":
                if normalized_ct not in ALLOWED_CONTENT_TYPES:
                    raise ImageValidationError(
                        f"Tipo MIME no permitido: {normalized_ct}"
                    )
                if normalized_ct not in ALLOWED_IMAGE_FORMATS[ext]:
                    raise ImageValidationError(
                        f"El tipo MIME ({normalized_ct}) no coincide con el contenido real ({canonical_mime})"
                    )

        if filename:
            file_ext = Path(filename).suffix.lower()
            if file_ext == ".jpeg":
                file_ext = ".jpg"
            if file_ext and file_ext not in ALLOWED_IMAGE_FORMATS:
                raise ImageValidationError(
                    f"Extensión no permitida: {file_ext}. Use .jpg, .jpeg, .png o .webp"
                )

        return ext, canonical_mime

    def save_product_image(
        self,
        product_id: int,
        data: bytes,
        *,
        content_type: str | None = None,
        filename: str | None = None,
    ) -> StoredImage:
        """Persist a validated image atomically and return its metadata and public URL."""
        ext, canonical_mime = self.validate_image(
            data, content_type=content_type, filename=filename
        )
        self.products_dir.mkdir(parents=True, exist_ok=True)

        stored_name = f"product_{int(product_id)}_{uuid.uuid4().hex}{ext}"
        target_path = (self.products_dir / stored_name).resolve()
        if not target_path.is_relative_to(self.products_dir):
            raise MediaStorageError("Ruta de almacenamiento inválida")

        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=self.products_dir, prefix=".tmp_", suffix=ext, delete=False
            ) as tmp:
                tmp.write(data)
                temp_path = Path(tmp.name)
            os.replace(temp_path, target_path)
            temp_path = None
        finally:
            if temp_path is not None and temp_path.exists():
                temp_path.unlink(missing_ok=True)

        relative_path = f"products/{stored_name}"
        base_prefix = "" if self.url_prefix == "/" else self.url_prefix
        url = f"{base_prefix}/{relative_path}"
        return StoredImage(
            relative_path=relative_path,
            url=url,
            size_bytes=len(data),
            content_type=canonical_mime,
        )

    def resolve_managed_path(self, image_url: str | None) -> Path | None:
        """Resolve an image URL to a local file path only if it sits inside products_dir."""
        if not image_url:
            return None
        expected_prefix = (
            "/products/"
            if self.url_prefix == "/"
            else f"{self.url_prefix}/products/"
        )
        if not image_url.startswith(expected_prefix):
            return None
        rel_name = image_url[len(expected_prefix) :]
        if not rel_name or "/" in rel_name or "\\" in rel_name:
            return None
        candidate = (self.products_dir / rel_name).resolve()
        if not candidate.is_relative_to(self.products_dir):
            return None
        return candidate

    def delete_by_url(self, image_url: str | None) -> bool:
        """Delete a previously stored product image if it is managed by this storage."""
        path = self.resolve_managed_path(image_url)
        if path is None or not path.is_file():
            return False
        path.unlink(missing_ok=True)
        return True


def upload_product_image(
    *,
    conn: sqlite3.Connection,
    storage: MediaStorage,
    product_id: int,
    data: bytes,
    content_type: str | None = None,
    filename: str | None = None,
    updated_at: str | None = None,
) -> Product:
    """Attach or replace a product's image without modifying price, cost, or sales."""
    products = ProductRepository(conn)
    existing = products.get_by_id(product_id)
    if existing is None:
        raise NotFoundError(f"Producto {product_id} no encontrado")

    stored = storage.save_product_image(
        product_id=product_id,
        data=data,
        content_type=content_type,
        filename=filename,
    )
    try:
        updated = products.update_image_url(
            product_id, stored.url, updated_at=updated_at
        )
    except Exception:
        storage.delete_by_url(stored.url)
        raise

    if existing.image_url and existing.image_url != stored.url:
        storage.delete_by_url(existing.image_url)

    return updated
