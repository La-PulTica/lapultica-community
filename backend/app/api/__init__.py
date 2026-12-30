"""API layer package for La PulTica."""

from .storage import (
    ALLOWED_CONTENT_TYPES,
    ALLOWED_IMAGE_FORMATS,
    DEFAULT_MAX_IMAGE_BYTES,
    DEFAULT_MEDIA_DIR,
    DEFAULT_MEDIA_URL_PREFIX,
    ImageTooLargeError,
    ImageValidationError,
    MediaStorage,
    MediaStorageError,
    StoredImage,
    detect_image_format,
    upload_product_image,
)

__all__ = [
    "ALLOWED_CONTENT_TYPES",
    "ALLOWED_IMAGE_FORMATS",
    "DEFAULT_MAX_IMAGE_BYTES",
    "DEFAULT_MEDIA_DIR",
    "DEFAULT_MEDIA_URL_PREFIX",
    "ImageTooLargeError",
    "ImageValidationError",
    "MediaStorage",
    "MediaStorageError",
    "StoredImage",
    "detect_image_format",
    "upload_product_image",
]
