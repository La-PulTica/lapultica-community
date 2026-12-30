"""FastAPI router for products catalog lookup, creation, and image upload."""

from __future__ import annotations

from collections.abc import Callable, Iterator
import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from app.core import (
    DEFAULT_DB_PATH,
    NotFoundError,
    Product,
    ProductRepository,
    ValidationError,
    connect,
)

from .storage import (
    ImageTooLargeError,
    ImageValidationError,
    MediaStorage,
    upload_product_image,
)

ConnProvider = Callable[[], Iterator[sqlite3.Connection]]
StorageProvider = Callable[[], MediaStorage]


def _default_get_conn() -> Iterator[sqlite3.Connection]:
    conn = connect(DEFAULT_DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


def _default_get_storage() -> MediaStorage:
    return MediaStorage.from_env()


class CreateProductRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    barcode: str
    name: str
    price_crc: StrictInt = Field(gt=0)
    cost_crc: StrictInt = Field(default=0, ge=0)
    stock_qty: StrictInt = Field(default=0, ge=0)
    active: StrictBool | None = None
    is_active: StrictBool | None = None
    is_favorite: StrictBool = False
    favorite_order: StrictInt | None = Field(default=None, ge=0)


class UpdateProductRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    barcode: str | None = None
    name: str | None = None
    price_crc: StrictInt | None = Field(default=None, gt=0)
    cost_crc: StrictInt | None = Field(default=None, ge=0)
    stock_qty: StrictInt | None = Field(default=None, ge=0)
    active: StrictBool | None = None
    is_active: StrictBool | None = None
    is_favorite: StrictBool | None = None
    favorite_order: StrictInt | None = Field(default=None, ge=0)


def _product_public_dict(product: Product) -> dict[str, Any]:
    """Serialize a product for POS/Caja responses without exposing cost_crc."""
    return {
        "id": product.id,
        "barcode": product.barcode,
        "name": product.name,
        "price_crc": product.price_crc,
        "image_url": product.image_url,
        "active": product.active,
        "is_active": product.active,
        "stock_qty": product.stock_qty,
        "is_favorite": product.is_favorite,
        "favorite_order": product.favorite_order,
        "updated_at": product.updated_at,
    }


def _product_to_dict(product: Product) -> dict[str, Any]:
    return {
        "id": product.id,
        "barcode": product.barcode,
        "name": product.name,
        "price_crc": product.price_crc,
        "cost_crc": product.cost_crc,
        "image_url": product.image_url,
        "active": product.active,
        "is_active": product.active,
        "stock_qty": product.stock_qty,
        "is_favorite": product.is_favorite,
        "favorite_order": product.favorite_order,
        "updated_at": product.updated_at,
    }


def create_products_router(
    *,
    get_conn: ConnProvider = _default_get_conn,
    get_storage: StorageProvider = _default_get_storage,
) -> APIRouter:
    """Create the /api/products router with injectable connection and storage providers."""
    api_router = APIRouter(prefix="/api/products", tags=["products"])

    @api_router.get("", status_code=status.HTTP_200_OK)
    def list_products(
        q: str | None = Query(default=None, description="Buscar por nombre o código de barras"),
        active_only: bool = Query(default=True),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        repo = ProductRepository(conn)
        items = (
            repo.search(q, active_only=active_only)
            if q is not None and q.strip() != ""
            else repo.list_all(active_only=active_only)
        )
        return [_product_public_dict(product) for product in items]

    @api_router.get("/inventory", status_code=status.HTTP_200_OK)
    def list_inventory_products(
        q: str | None = Query(default=None),
        active_only: bool = Query(default=False),
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        repo = ProductRepository(conn)
        items = (
            repo.search(q, active_only=active_only)
            if q is not None and q.strip() != ""
            else repo.list_all(active_only=active_only)
        )
        return [_product_to_dict(product) for product in items]

    @api_router.get("/favorites", status_code=status.HTTP_200_OK)
    def list_favorite_products(
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> list[dict[str, Any]]:
        return [
            _product_public_dict(product)
            for product in ProductRepository(conn).list_favorites()
        ]

    @api_router.get("/barcode/{barcode}", status_code=status.HTTP_200_OK)
    def get_product_by_barcode(
        barcode: str,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        repo = ProductRepository(conn)
        product = repo.get_by_barcode(barcode)
        if product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Producto con barcode '{barcode.strip()}' no encontrado",
            )
        return _product_public_dict(product)

    @api_router.get("/{product_id}", status_code=status.HTTP_200_OK)
    def get_product(
        product_id: int,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        repo = ProductRepository(conn)
        product = repo.get_by_id(product_id)
        if product is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Producto {product_id} no encontrado",
            )
        return _product_public_dict(product)

    @api_router.post("", status_code=status.HTTP_201_CREATED)
    def create_product(
        payload: CreateProductRequest,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        repo = ProductRepository(conn)
        if "active" in payload.model_fields_set and payload.active is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="active no puede ser nulo",
            )
        if "is_active" in payload.model_fields_set and payload.is_active is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="is_active no puede ser nulo",
            )
        if (
            payload.active is not None
            and payload.is_active is not None
            and payload.active != payload.is_active
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="active e is_active no pueden tener valores distintos",
            )
        try:
            created = repo.create(
                barcode=payload.barcode,
                name=payload.name,
                price_crc=payload.price_crc,
                cost_crc=payload.cost_crc,
                image_url=None,
                stock_qty=payload.stock_qty,
                active=(
                    payload.is_active
                    if payload.is_active is not None
                    else payload.active if payload.active is not None else True
                ),
                is_favorite=payload.is_favorite,
                favorite_order=payload.favorite_order,
            )
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ya existe un producto con barcode '{payload.barcode.strip()}'",
            ) from exc
        return _product_to_dict(created)

    @api_router.put("/{product_id}", status_code=status.HTTP_200_OK)
    @api_router.patch("/{product_id}", status_code=status.HTTP_200_OK)
    def update_product(
        product_id: int,
        payload: UpdateProductRequest,
        conn: sqlite3.Connection = Depends(get_conn),
    ) -> dict[str, Any]:
        repo = ProductRepository(conn)
        existing = repo.get_by_id(product_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Producto {product_id} no encontrado",
            )
        fields = payload.model_fields_set
        if "price_crc" not in fields or payload.price_crc is None:
            if "price_crc" in fields:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="price_crc no puede ser nulo",
                )
            price_crc = existing.price_crc
        else:
            price_crc = payload.price_crc
        if "barcode" in fields and payload.barcode is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="barcode no puede ser nulo",
            )
        if "name" in fields and payload.name is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="name no puede ser nulo",
            )
        if "cost_crc" in fields and payload.cost_crc is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="cost_crc no puede ser nulo",
            )
        if "stock_qty" in fields and payload.stock_qty is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="stock_qty no puede ser nulo",
            )
        if "active" in fields and payload.active is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="active no puede ser nulo",
            )
        if "is_active" in fields and payload.is_active is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="is_active no puede ser nulo",
            )
        if "is_favorite" in fields and payload.is_favorite is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="is_favorite no puede ser nulo",
            )
        if (
            payload.active is not None
            and payload.is_active is not None
            and payload.active != payload.is_active
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="active e is_active no pueden tener valores distintos",
            )
        try:
            updated = repo.update_catalog_entry(
                product_id,
                barcode=payload.barcode,
                name=payload.name if payload.name is not None else existing.name,
                price_crc=price_crc,
                cost_crc=payload.cost_crc,
                update_cost="cost_crc" in fields,
                stock_qty=payload.stock_qty,
                active=(
                    payload.is_active
                    if payload.is_active is not None
                    else payload.active
                ),
                is_favorite=payload.is_favorite,
                favorite_order=payload.favorite_order,
                update_favorite_order="favorite_order" in fields,
            )
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Ya existe un producto con barcode '{(payload.barcode or existing.barcode).strip()}'",
            ) from exc
        return _product_to_dict(updated)

    @api_router.put("/{product_id}/image", status_code=status.HTTP_200_OK)
    async def put_product_image(
        product_id: int,
        file: UploadFile = File(...),
        conn: sqlite3.Connection = Depends(get_conn),
        storage: MediaStorage = Depends(get_storage),
    ) -> dict[str, Any]:
        payload = await file.read(storage.max_bytes + 1)
        try:
            updated = upload_product_image(
                conn=conn,
                storage=storage,
                product_id=product_id,
                data=payload,
                content_type=file.content_type,
                filename=file.filename,
            )
        except NotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except ImageTooLargeError as exc:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc)
            ) from exc
        except (ImageValidationError, ValidationError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc

        return _product_to_dict(updated)

    @api_router.delete("/{product_id}/image", status_code=status.HTTP_200_OK)
    def delete_product_image(
        product_id: int,
        conn: sqlite3.Connection = Depends(get_conn),
        storage: MediaStorage = Depends(get_storage),
    ) -> dict[str, Any]:
        repo = ProductRepository(conn)
        existing = repo.get_by_id(product_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Producto {product_id} no encontrado",
            )
        try:
            updated = repo.update_image_url(product_id, None)
        except ValidationError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
            ) from exc
        if existing.image_url:
            storage.delete_by_url(existing.image_url)
        return _product_to_dict(updated)

    return api_router


router = create_products_router()
